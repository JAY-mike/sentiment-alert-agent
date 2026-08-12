import pytest
from sqlalchemy import select
from sqlalchemy.ext.asyncio import async_sessionmaker

from app.database import create_database_engine
from app.models import Alert, Base, Result, Task, WorkflowEvent, WorkflowRun
from app.services.analyzer import analyze_task
from app.services.response_planner import ResponsePlan


@pytest.mark.anyio
async def test_ingestion_mode_can_skip_baseline_alert_creation(monkeypatch: pytest.MonkeyPatch) -> None:
    from app.services import analyzer as analyzer_module
    from app.services.sentiment import SentimentAnalysis

    class OneArticleFetcher:
        async def fetch(self, _topic: str):
            from app.services.fetcher import NewsArticle

            return [
                NewsArticle(
                    "Investigation headline",
                    "https://example.com/ingestion-mode",
                    "Regulators opened an investigation.",
                )
            ]

    async def fake_analysis(_title: str, _content: str, **_: object) -> SentimentAnalysis:
        return SentimentAnalysis(
            sentiment="negative",
            risk_level="high",
            should_alert=True,
            summary="Needs review.",
            evidence="Regulators opened an investigation.",
        )

    monkeypatch.setattr(analyzer_module, "FixtureFetcher", OneArticleFetcher)
    monkeypatch.setattr(analyzer_module, "analyze_with_fallback", fake_analysis)
    monkeypatch.setattr(analyzer_module, "get_response_planner", lambda: None)
    database_engine = create_database_engine("sqlite+aiosqlite:///:memory:")
    async with database_engine.begin() as connection:
        await connection.run_sync(Base.metadata.create_all)
    session_factory = async_sessionmaker(database_engine, expire_on_commit=False)

    async with session_factory() as session:
        task = Task(topic="Tesla")
        session.add(task)
        await session.commit()
        run = await analyze_task(session, task, create_alerts=False)
        alerts = list((await session.scalars(select(Alert))).all())
        workflow = await session.get(WorkflowRun, run.workflow_run_id)
        events = list(
            (
                await session.scalars(
                    select(WorkflowEvent).where(WorkflowEvent.run_id == run.workflow_run_id)
                )
            ).all()
        )

    assert run.new_results == 1
    assert run.created_alerts == 0
    assert alerts == []
    assert workflow is not None
    assert workflow.status == "completed"
    assert {event.stage for event in events} >= {"workflow", "fetch", "triage", "response_escalation"}
    await database_engine.dispose()


@pytest.mark.anyio
async def test_high_risk_result_gets_response_plan_when_configured(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    from app.services import analyzer as analyzer_module
    from app.services.sentiment import SentimentAnalysis

    class OneArticleFetcher:
        async def fetch(self, _topic: str):
            from app.services.fetcher import NewsArticle

            return [
                NewsArticle(
                    "Recall headline",
                    "https://example.com/response-plan",
                    "The company issued a safety recall.",
                )
            ]

    class FakeResponsePlanner:
        async def generate(self, _result: Result) -> ResponsePlan:
            return ResponsePlan(
                urgency="high",
                recommended_actions=["Verify the recall scope."],
                user_message="A high-risk recall requires review.",
                rationale="The article reports a safety recall.",
                model="response-model",
                total_tokens=12,
            )

    async def fake_analysis(_title: str, _content: str, **_: object) -> SentimentAnalysis:
        return SentimentAnalysis(
            sentiment="negative",
            risk_level="high",
            should_alert=True,
            summary="Recall risk.",
            evidence="The company issued a safety recall.",
        )

    monkeypatch.setattr(analyzer_module, "FixtureFetcher", OneArticleFetcher)
    monkeypatch.setattr(analyzer_module, "analyze_with_fallback", fake_analysis)
    monkeypatch.setattr(analyzer_module, "get_response_planner", lambda: FakeResponsePlanner())
    database_engine = create_database_engine("sqlite+aiosqlite:///:memory:")
    async with database_engine.begin() as connection:
        await connection.run_sync(Base.metadata.create_all)
    session_factory = async_sessionmaker(database_engine, expire_on_commit=False)

    async with session_factory() as session:
        task = Task(topic="Tesla")
        session.add(task)
        await session.commit()
        run = await analyze_task(session, task)
        result = await session.scalar(select(Result).where(Result.task_id == task.id))
        escalation = await session.scalar(
            select(WorkflowEvent).where(
                WorkflowEvent.run_id == run.workflow_run_id,
                WorkflowEvent.stage == "response_escalation",
                WorkflowEvent.message == "response plan generated",
            )
        )

    assert result is not None
    assert result.analysis is not None
    assert result.analysis["response_plan"]["model"] == "response-model"
    assert escalation is not None
    await database_engine.dispose()
