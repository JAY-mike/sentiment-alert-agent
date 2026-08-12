import asyncio
import json
from collections.abc import Sequence

import pytest
from pydantic import BaseModel
from sqlalchemy import select
from sqlalchemy.ext.asyncio import async_sessionmaker

from app.agent.engine import ControlledReActEngine
from app.agent.schemas import (
    CreateAlertInput,
    FinalDecision,
    ModelDecisionResponse,
    SearchNewsInput,
    ToolDecision,
)
from app.agent.tools import AgentTool
from app.database import create_database_engine
from app.models import Alert, AgentStep, AgentTrace, Base, Result, Task


class ScriptedModel:
    def __init__(self, decisions: Sequence[ToolDecision | FinalDecision]) -> None:
        self.decisions = list(decisions)

    async def decide(self, messages, tools, max_output_tokens) -> ModelDecisionResponse:
        decision = self.decisions.pop(0)
        return ModelDecisionResponse(
            decision=decision,
            total_tokens=10,
            raw_content=json.dumps(decision.model_dump()),
        )


async def make_session() -> tuple[object, object, Task]:
    engine = create_database_engine("sqlite+aiosqlite:///:memory:")
    async with engine.begin() as connection:
        await connection.run_sync(Base.metadata.create_all)
    session_factory = async_sessionmaker(engine, expire_on_commit=False)
    session = session_factory()
    task = Task(id="task-agent", topic="Tesla reputation risk")
    session.add(task)
    await session.flush()
    session.add(
        Result(
            id="result-agent",
            task_id=task.id,
            source_url="https://example.com/agent-result",
            title="Regulator opens investigation",
            content="Regulators opened an investigation after a safety complaint.",
            analysis={"risk_level": "high", "sentiment": "negative"},
        )
    )
    await session.commit()
    return engine, session, task


@pytest.mark.anyio
async def test_agent_can_verify_and_create_an_evidence_backed_alert() -> None:
    engine, session, task = await make_session()
    model = ScriptedModel(
        [
            ToolDecision(kind="tool", tool_name="search_news", arguments={"query": "investigation"}),
            ToolDecision(kind="tool", tool_name="verify_event", arguments={"result_id": "result-agent"}),
            ToolDecision(
                kind="tool",
                tool_name="create_alert",
                arguments={
                    "result_id": "result-agent",
                    "summary": "Investigation requires review.",
                    "evidence": "Regulators opened an investigation",
                },
            ),
            FinalDecision(kind="final", summary="Created an evidence-backed alert."),
        ]
    )
    run = await ControlledReActEngine(model).run(session, task)

    alert = await session.scalar(select(Alert).where(Alert.result_id == "result-agent"))
    trace = await session.get(AgentTrace, run.trace_id)
    steps = list((await session.scalars(select(AgentStep))).all())
    assert run.status == "completed"
    assert alert is not None
    assert trace is not None and trace.termination_reason == "final_answer"
    assert len(steps) == 4
    await session.close()
    await engine.dispose()


@pytest.mark.anyio
async def test_repeated_tool_call_stops_the_agent() -> None:
    engine, session, task = await make_session()
    decision = ToolDecision(kind="tool", tool_name="search_news", arguments={"query": "investigation"})
    run = await ControlledReActEngine(ScriptedModel([decision, decision])).run(session, task)

    assert run.status == "stopped"
    assert run.termination_reason == "repeated_tool_call"
    await session.close()
    await engine.dispose()


@pytest.mark.anyio
async def test_agent_cannot_create_an_alert_without_verifying_the_result() -> None:
    engine, session, task = await make_session()
    model = ScriptedModel(
        [
            ToolDecision(
                kind="tool",
                tool_name="create_alert",
                arguments={
                    "result_id": "result-agent",
                    "summary": "Unverified alert.",
                    "evidence": "Regulators opened an investigation",
                },
            ),
            FinalDecision(kind="final", summary="Stopped after the rejected action."),
        ]
    )

    run = await ControlledReActEngine(model).run(session, task)
    alert = await session.scalar(select(Alert).where(Alert.result_id == "result-agent"))
    step = await session.scalar(select(AgentStep).where(AgentStep.step_number == 1))

    assert run.status == "completed"
    assert alert is None
    assert step is not None
    assert step.error_message == "result must be verified before creating an alert"
    await session.close()
    await engine.dispose()


class SlowInput(BaseModel):
    query: str


@pytest.mark.anyio
async def test_tool_timeout_is_recorded_and_model_can_finish() -> None:
    async def slow_tool(_, __):
        await asyncio.sleep(0.05)
        return {"status": "unexpected"}

    engine, session, task = await make_session()
    slow = AgentTool("slow_tool", "A deliberately slow test tool.", SlowInput, slow_tool)
    model = ScriptedModel(
        [
            ToolDecision(kind="tool", tool_name="slow_tool", arguments={"query": "x"}),
            FinalDecision(kind="final", summary="Finished after a tool timeout."),
        ]
    )
    run = await ControlledReActEngine(
        model, tools=(slow,), tool_timeout_seconds=0.001
    ).run(session, task)

    step = await session.scalar(select(AgentStep).where(AgentStep.step_number == 1))
    assert run.status == "completed"
    assert step is not None and step.error_message == "tool timeout"
    await session.close()
    await engine.dispose()
