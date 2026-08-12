import pytest
from sqlalchemy import select
from sqlalchemy.ext.asyncio import async_sessionmaker

from app.agent.langgraph_engine import LangGraphAgentEngine
from app.agent.schemas import FinalDecision, ToolDecision
from app.database import create_database_engine
from app.models import Alert, AgentStep, Base, Result, Task
from tests.test_agent_engine import ScriptedModel


@pytest.mark.anyio
async def test_langgraph_reuses_the_same_tool_contract_and_terminates() -> None:
    database_engine = create_database_engine("sqlite+aiosqlite:///:memory:")
    async with database_engine.begin() as connection:
        await connection.run_sync(Base.metadata.create_all)
    session_factory = async_sessionmaker(database_engine, expire_on_commit=False)
    async with session_factory() as session:
        task = Task(id="graph-task", topic="Tesla reputation risk")
        session.add(task)
        await session.flush()
        session.add(
            Result(
                id="graph-result",
                task_id=task.id,
                source_url="https://example.com/graph-result",
                title="Investigation opened",
                content="Regulators opened an investigation.",
                analysis={"risk_level": "high"},
            )
        )
        await session.commit()
        model = ScriptedModel(
            [
                ToolDecision(kind="tool", tool_name="verify_event", arguments={"result_id": "graph-result"}),
                FinalDecision(kind="final", summary="Verified source."),
            ]
        )
        run = await LangGraphAgentEngine(model).run(session, task)
        steps = list((await session.scalars(select(AgentStep))).all())

    assert run.status == "completed"
    assert run.termination_reason == "final_answer"
    assert len(steps) == 2
    await database_engine.dispose()


@pytest.mark.anyio
async def test_langgraph_rejects_alert_creation_without_verification() -> None:
    database_engine = create_database_engine("sqlite+aiosqlite:///:memory:")
    async with database_engine.begin() as connection:
        await connection.run_sync(Base.metadata.create_all)
    session_factory = async_sessionmaker(database_engine, expire_on_commit=False)
    async with session_factory() as session:
        task = Task(id="graph-unverified-task", topic="Tesla reputation risk")
        session.add(task)
        await session.flush()
        session.add(
            Result(
                id="graph-unverified-result",
                task_id=task.id,
                source_url="https://example.com/graph-unverified-result",
                title="Investigation opened",
                content="Regulators opened an investigation.",
                analysis={"risk_level": "high"},
            )
        )
        await session.commit()
        model = ScriptedModel(
            [
                ToolDecision(
                    kind="tool",
                    tool_name="create_alert",
                    arguments={
                        "result_id": "graph-unverified-result",
                        "summary": "Unverified alert.",
                        "evidence": "Regulators opened an investigation",
                    },
                ),
                FinalDecision(kind="final", summary="Stopped after the rejected action."),
            ]
        )
        run = await LangGraphAgentEngine(model).run(session, task)
        alert = await session.scalar(
            select(Alert).where(Alert.result_id == "graph-unverified-result")
        )
        step = await session.scalar(select(AgentStep).where(AgentStep.step_number == 1))

    assert run.status == "completed"
    assert alert is None
    assert step is not None
    assert step.error_message == "result must be verified before creating an alert"
    await database_engine.dispose()
