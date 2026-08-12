import asyncio
import json
from collections.abc import Sequence
from time import perf_counter
from typing import Any, TypedDict

from langchain_core.runnables.config import RunnableConfig
from langgraph.graph import END, START, StateGraph
from sqlalchemy.ext.asyncio import AsyncSession

from app.agent.engine import AgentModel, AgentRun, OpenAICompatibleAgentModel
from app.agent.schemas import FinalDecision, ToolDecision
from app.agent.tools import AgentTool, ToolContext, default_tools
from app.config import get_settings
from app.models import AgentStep, AgentTrace, Task


class AgentGraphState(TypedDict, total=False):
    messages: list[dict[str, str]]
    decision: dict[str, Any]
    next_tool: str | None
    tool_arguments: dict[str, Any]
    tool_result: dict[str, Any]
    step_number: int
    total_tokens: int
    seen_calls: list[str]
    verified_result_ids: list[str]
    records: list[dict[str, Any]]
    status: str
    termination_reason: str
    summary: str | None


class LangGraphAgentEngine:
    """使用与 ReAct 相同的模型和工具契约进行 LangGraph 编排。"""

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
    def from_settings(cls) -> "LangGraphAgentEngine":
        settings = get_settings()
        return cls(
            OpenAICompatibleAgentModel(settings),
            max_steps=settings.agent_max_steps,
            max_total_tokens=settings.agent_max_total_tokens,
            llm_timeout_seconds=settings.agent_llm_timeout_seconds,
            tool_timeout_seconds=settings.agent_tool_timeout_seconds,
        )

    def _build_graph(self):
        builder = StateGraph(AgentGraphState)
        builder.add_node("decide", self._decide)
        builder.add_node("execute", self._execute)
        builder.add_node("finish", self._finish)
        builder.add_edge(START, "decide")
        builder.add_conditional_edges(
            "decide", self._after_decide, {"execute": "execute", "finish": "finish"}
        )
        builder.add_edge("execute", "decide")
        builder.add_edge("finish", END)
        return builder.compile()

    async def run(self, session: AsyncSession, task: Task) -> AgentRun:
        trace = AgentTrace(
            task_id=task.id,
            status="running",
            input_data={"topic": task.topic, "max_steps": self.max_steps, "engine": "langgraph"},
        )
        session.add(trace)
        await session.flush()
        await session.commit()
        initial: AgentGraphState = {
            "messages": [
                {
                    "role": "user",
                    "content": (
                        f"Investigate the current analyzed news for topic: {task.topic}. "
                        "Use evidence-backed tools and finish with a concise outcome."
                    ),
                }
            ],
            "step_number": 0,
            "total_tokens": 0,
            "seen_calls": [],
            "verified_result_ids": [],
            "records": [],
            "status": "running",
            "termination_reason": "",
            "summary": None,
        }
        state = await self._build_graph().ainvoke(
            initial,
            config={
                "configurable": {
                    "task": task,
                    "session": session,
                    "trace_id": trace.id,
                }
            },
        )

        trace.status = state["status"]
        trace.termination_reason = state["termination_reason"][:128]
        await session.commit()
        return AgentRun(
            trace_id=trace.id,
            status=state["status"],
            termination_reason=state["termination_reason"],
            total_tokens=state["total_tokens"],
            summary=state.get("summary"),
        )

    async def _decide(self, state: AgentGraphState, config: RunnableConfig) -> AgentGraphState:
        if state["step_number"] >= self.max_steps:
            return {"status": "stopped", "termination_reason": "max_steps_reached"}
        task = config["configurable"]["task"]
        started_at = perf_counter()
        try:
            response = await asyncio.wait_for(
                self.model.decide(
                    state["messages"],
                    [tool.schema for tool in self.tools.values()],
                    max_output_tokens=600,
                ),
                timeout=self.llm_timeout_seconds,
            )
            duration_ms = int((perf_counter() - started_at) * 1000)
        except TimeoutError:
            return {"status": "failed", "termination_reason": "model_timeout"}
        except (KeyError, TypeError, ValueError) as error:
            return {"status": "failed", "termination_reason": f"model_error: {error}"}

        decision = response.decision
        total_tokens = state["total_tokens"] + response.total_tokens
        step_number = state["step_number"] + 1
        records = list(state.get("records", []))
        if total_tokens > self.max_total_tokens:
            records.append(
                {
                    "step_number": step_number,
                    "output_data": {"decision": decision.model_dump()},
                    "duration_ms": duration_ms,
                    "error_message": "token budget exhausted",
                }
            )
            await self._persist_record(config, trace_record=records[-1])
            return {
                "step_number": step_number,
                "total_tokens": total_tokens,
                "records": records,
                "status": "stopped",
                "termination_reason": "token_budget_exhausted",
            }

        if isinstance(decision, FinalDecision):
            records.append(
                {
                    "step_number": step_number,
                    "output_data": {"decision": "final", "summary": decision.summary},
                    "duration_ms": duration_ms,
                }
            )
            await self._persist_record(config, trace_record=records[-1])
            return {
                "step_number": step_number,
                "total_tokens": total_tokens,
                "records": records,
                "status": "completed",
                "termination_reason": "final_answer",
                "summary": decision.summary,
            }

        assert isinstance(decision, ToolDecision)
        call_key = f"{decision.tool_name}:{json.dumps(decision.arguments, sort_keys=True)}"
        if call_key in state["seen_calls"]:
            records.append(
                {
                    "step_number": step_number,
                    "tool_name": decision.tool_name,
                    "input_data": decision.arguments,
                    "duration_ms": duration_ms,
                    "error_message": "repeated tool call",
                }
            )
            await self._persist_record(config, trace_record=records[-1])
            return {
                "step_number": step_number,
                "total_tokens": total_tokens,
                "records": records,
                "status": "stopped",
                "termination_reason": "repeated_tool_call",
            }
        return {
            "decision": decision.model_dump(),
            "next_tool": decision.tool_name,
            "tool_arguments": decision.arguments,
            "step_number": step_number,
            "total_tokens": total_tokens,
            "seen_calls": [*state["seen_calls"], call_key],
            "records": records,
            "messages": [
                *state["messages"],
                {"role": "assistant", "content": response.raw_content},
            ],
        }

    @staticmethod
    def _after_decide(state: AgentGraphState) -> str:
        return "execute" if state.get("next_tool") and state.get("status") == "running" else "finish"

    async def _execute(self, state: AgentGraphState, config: RunnableConfig) -> AgentGraphState:
        task = config["configurable"]["task"]
        session = config["configurable"]["session"]
        tool_name = state["next_tool"]
        tool = self.tools.get(tool_name)
        result: dict[str, Any]
        error_message: str | None = None
        started_at = perf_counter()
        context = ToolContext(
            session=session,
            task=task,
            verified_result_ids=set(state.get("verified_result_ids", [])),
        )
        if tool is None:
            result = {"error": f"unknown tool: {tool_name}"}
            error_message = result["error"]
        else:
            try:
                result = await asyncio.wait_for(
                    tool.execute(context, state["tool_arguments"]),
                    timeout=self.tool_timeout_seconds,
                )
            except TimeoutError:
                result = {"error": "tool timeout"}
                error_message = "tool timeout"
            except (TypeError, ValueError) as error:
                result = {"error": str(error)}
                error_message = str(error)
        record = {
            "step_number": state["step_number"],
            "tool_name": tool_name,
            "input_data": state["tool_arguments"],
            "output_data": result,
            "duration_ms": int((perf_counter() - started_at) * 1000),
            "error_message": error_message,
        }
        await self._persist_record(config, trace_record=record)
        return {
            "records": [*state.get("records", []), record],
            "messages": [
                *state["messages"],
                {"role": "user", "content": f"Tool result: {json.dumps(result)}"},
            ],
            "next_tool": None,
            "tool_result": result,
            "verified_result_ids": sorted(context.verified_result_ids),
        }

    @staticmethod
    def _finish(state: AgentGraphState) -> AgentGraphState:
        return state

    @staticmethod
    async def _persist_record(config: RunnableConfig, trace_record: dict[str, Any]) -> None:
        session = config["configurable"]["session"]
        trace_id = config["configurable"]["trace_id"]
        session.add(AgentStep(trace_id=trace_id, **trace_record))
        await session.commit()
