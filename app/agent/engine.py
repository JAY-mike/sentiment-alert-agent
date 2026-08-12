import asyncio
import json
from collections.abc import Sequence
from dataclasses import dataclass
from time import perf_counter
from typing import Any, Protocol

import httpx
from sqlalchemy.ext.asyncio import AsyncSession

from app.agent.schemas import (
    FinalDecision,
    ModelDecisionResponse,
    ToolDecision,
    agent_decision_adapter,
)
from app.agent.tools import AgentTool, ToolContext, default_tools
from app.config import Settings, get_settings
from app.models import AgentStep, AgentTrace, Task


class AgentModelUnavailable(RuntimeError):
    pass


class AgentModel(Protocol):
    async def decide(
        self,
        messages: Sequence[dict[str, str]],
        tools: Sequence[dict[str, Any]],
        max_output_tokens: int,
    ) -> ModelDecisionResponse: ...


class OpenAICompatibleAgentModel:
    def __init__(self, settings: Settings) -> None:
        if not all((settings.llm_base_url, settings.llm_api_key, settings.llm_model)):
            raise AgentModelUnavailable("LLM configuration is incomplete")
        self.base_url = settings.llm_base_url.rstrip("/")
        self.api_key = settings.llm_api_key
        self.model = settings.llm_model

    async def decide(
        self,
        messages: Sequence[dict[str, str]],
        tools: Sequence[dict[str, Any]],
        max_output_tokens: int,
    ) -> ModelDecisionResponse:
        system_message = {
            "role": "system",
            "content": (
                "You are a controlled reputation-risk investigation agent. Choose only "
                "from the supplied tools. Return JSON only. A tool decision is "
                '{"kind":"tool","tool_name":"...","arguments":{...}}. '
                "A final decision is {\"kind\":\"final\",\"summary\":\"...\"}. "
                "Never create an alert without first verifying the source. Available tools: "
                f"{json.dumps(list(tools))}"
            ),
        }
        payload = {
            "model": self.model,
            "messages": [system_message, *messages],
            "response_format": {"type": "json_object"},
            "temperature": 0,
            "max_tokens": max_output_tokens,
        }
        async with httpx.AsyncClient(timeout=20.0) as client:
            response = await client.post(
                f"{self.base_url}/chat/completions",
                headers={"Authorization": f"Bearer {self.api_key}"},
                json=payload,
            )
            response.raise_for_status()

        response_json = response.json()
        raw_content = response_json["choices"][0]["message"]["content"]
        decision = agent_decision_adapter.validate_python(json.loads(raw_content))
        usage = response_json.get("usage", {})
        total_tokens = usage.get("total_tokens", max_output_tokens)
        return ModelDecisionResponse(
            decision=decision,
            total_tokens=total_tokens,
            raw_content=raw_content,
        )


@dataclass(frozen=True)
class AgentRun:
    trace_id: str
    status: str
    termination_reason: str
    total_tokens: int
    summary: str | None


class ControlledReActEngine:
    def __init__(
        self,
        model: AgentModel,
        tools: Sequence[AgentTool] | None = None,
        *,
        max_steps: int = 5,
        max_total_tokens: int = 4000,
        llm_timeout_seconds: float = 20.0,
        tool_timeout_seconds: float = 10.0,
    ) -> None:
        self.model = model
        self.tools = {tool.name: tool for tool in tools or default_tools()}
        self.max_steps = max_steps
        self.max_total_tokens = max_total_tokens
        self.llm_timeout_seconds = llm_timeout_seconds
        self.tool_timeout_seconds = tool_timeout_seconds

    @classmethod
    def from_settings(cls) -> "ControlledReActEngine":
        settings = get_settings()
        return cls(
            OpenAICompatibleAgentModel(settings),
            max_steps=settings.agent_max_steps,
            max_total_tokens=settings.agent_max_total_tokens,
            llm_timeout_seconds=settings.agent_llm_timeout_seconds,
            tool_timeout_seconds=settings.agent_tool_timeout_seconds,
        )

    async def run(self, session: AsyncSession, task: Task) -> AgentRun:
        trace = AgentTrace(
            task_id=task.id,
            status="running",
            input_data={"topic": task.topic, "max_steps": self.max_steps},
        )
        session.add(trace)
        await session.flush()

        messages: list[dict[str, str]] = [
            {
                "role": "user",
                "content": (
                    f"Investigate the current analyzed news for topic: {task.topic}. "
                    "Use evidence-backed tools and finish with a concise outcome."
                ),
            }
        ]
        tool_schemas = [tool.schema for tool in self.tools.values()]
        tool_context = ToolContext(session=session, task=task)
        seen_calls: set[str] = set()
        total_tokens = 0

        for step_number in range(1, self.max_steps + 1):
            try:
                started_at = perf_counter()
                response = await asyncio.wait_for(
                    self.model.decide(messages, tool_schemas, max_output_tokens=600),
                    timeout=self.llm_timeout_seconds,
                )
                duration_ms = int((perf_counter() - started_at) * 1000)
            except TimeoutError:
                return await self._finish(
                    session, trace, "failed", "model_timeout", total_tokens
                )
            except (AgentModelUnavailable, httpx.HTTPError, KeyError, TypeError, ValueError) as error:
                return await self._finish(
                    session, trace, "failed", f"model_error: {error}", total_tokens
                )

            total_tokens += response.total_tokens
            decision = response.decision
            if total_tokens > self.max_total_tokens:
                await self._record_step(
                    session,
                    trace.id,
                    step_number,
                    output_data={"decision": decision.model_dump()},
                    duration_ms=duration_ms,
                    error_message="token budget exhausted",
                )
                return await self._finish(
                    session, trace, "stopped", "token_budget_exhausted", total_tokens
                )

            if isinstance(decision, FinalDecision):
                await self._record_step(
                    session,
                    trace.id,
                    step_number,
                    output_data={"decision": "final", "summary": decision.summary},
                    duration_ms=duration_ms,
                )
                return await self._finish(
                    session,
                    trace,
                    "completed",
                    "final_answer",
                    total_tokens,
                    decision.summary,
                )

            assert isinstance(decision, ToolDecision)
            call_key = f"{decision.tool_name}:{json.dumps(decision.arguments, sort_keys=True)}"
            if call_key in seen_calls:
                await self._record_step(
                    session,
                    trace.id,
                    step_number,
                    tool_name=decision.tool_name,
                    input_data=decision.arguments,
                    duration_ms=duration_ms,
                    error_message="repeated tool call",
                )
                return await self._finish(
                    session, trace, "stopped", "repeated_tool_call", total_tokens
                )
            seen_calls.add(call_key)

            tool = self.tools.get(decision.tool_name)
            if tool is None:
                result = {"error": f"unknown tool: {decision.tool_name}"}
                await self._record_step(
                    session,
                    trace.id,
                    step_number,
                    tool_name=decision.tool_name,
                    input_data=decision.arguments,
                    output_data=result,
                    duration_ms=duration_ms,
                    error_message=result["error"],
                )
            else:
                result = await self._execute_tool(
                    session,
                    trace.id,
                    step_number,
                    tool,
                    tool_context,
                    decision,
                    duration_ms,
                )

            messages.extend(
                [
                    {"role": "assistant", "content": response.raw_content},
                    {"role": "user", "content": f"Tool result: {json.dumps(result)}"},
                ]
            )

        return await self._finish(
            session, trace, "stopped", "max_steps_reached", total_tokens
        )

    async def _execute_tool(
        self,
        session: AsyncSession,
        trace_id: str,
        step_number: int,
        tool: AgentTool,
        context: ToolContext,
        decision: ToolDecision,
        model_duration_ms: int,
    ) -> dict[str, Any]:
        started_at = perf_counter()
        try:
            result = await asyncio.wait_for(
                tool.execute(context, decision.arguments), timeout=self.tool_timeout_seconds
            )
            error_message = None
        except TimeoutError:
            result = {"error": "tool timeout"}
            error_message = "tool timeout"
        except (TypeError, ValueError) as error:
            result = {"error": str(error)}
            error_message = str(error)
        duration_ms = model_duration_ms + int((perf_counter() - started_at) * 1000)
        await self._record_step(
            session,
            trace_id,
            step_number,
            tool_name=tool.name,
            input_data=decision.arguments,
            output_data=result,
            duration_ms=duration_ms,
            error_message=error_message,
        )
        return result

    async def _record_step(
        self,
        session: AsyncSession,
        trace_id: str,
        step_number: int,
        *,
        tool_name: str | None = None,
        input_data: dict[str, Any] | None = None,
        output_data: dict[str, Any] | None = None,
        duration_ms: int | None = None,
        error_message: str | None = None,
    ) -> None:
        session.add(
            AgentStep(
                trace_id=trace_id,
                step_number=step_number,
                tool_name=tool_name,
                input_data=input_data,
                output_data=output_data,
                duration_ms=duration_ms,
                error_message=error_message,
            )
        )
        await session.flush()
        await session.commit()

    async def _finish(
        self,
        session: AsyncSession,
        trace: AgentTrace,
        status: str,
        termination_reason: str,
        total_tokens: int,
        summary: str | None = None,
    ) -> AgentRun:
        trace.status = status
        trace.termination_reason = termination_reason[:128]
        await session.commit()
        return AgentRun(
            trace_id=trace.id,
            status=status,
            termination_reason=termination_reason,
            total_tokens=total_tokens,
            summary=summary,
        )
