import json
from collections.abc import AsyncIterator, Sequence

import httpx
import pytest
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from app.agent.engine import ControlledReActEngine
from app.agent.schemas import FinalDecision, ModelDecisionResponse, ToolDecision
from app.database import create_database_engine, get_db
from app.main import app
from app.models import Base
from app.routers import agents, judges
from app.services import analyzer
from app.services.judge import JudgeVerdict
from app.services.sentiment import RuleBasedSentimentAnalyzer, SentimentAnalysis


class ScriptedAgentModel:
    def __init__(self, decisions: Sequence[ToolDecision | FinalDecision]) -> None:
        self.decisions = list(decisions)

    async def decide(self, messages, tools, max_output_tokens) -> ModelDecisionResponse:
        decision = self.decisions.pop(0)
        return ModelDecisionResponse(
            decision=decision,
            total_tokens=5,
            raw_content=json.dumps(decision.model_dump()),
        )


class FakeJudge:
    async def judge(self, _result) -> JudgeVerdict:
        return JudgeVerdict(
            verdict="pass",
            decision_score=5,
            evidence_score=5,
            evidence_is_exact=True,
            reasoning="Prediction is supported.",
            judge_model="test-judge",
            total_tokens=9,
        )


@pytest.mark.anyio
async def test_fixture_analysis_flow_is_idempotent_over_http(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    database_engine = create_database_engine("sqlite+aiosqlite:///:memory:")
    async with database_engine.begin() as connection:
        await connection.run_sync(Base.metadata.create_all)
    session_factory = async_sessionmaker(database_engine, expire_on_commit=False)

    async def override_get_db() -> AsyncIterator[AsyncSession]:
        async with session_factory() as session:
            yield session

    async def analyze_with_rules(
        title: str, content: str, **_: object
    ) -> SentimentAnalysis:
        return RuleBasedSentimentAnalyzer().analyze(title, content)

    app.dependency_overrides[get_db] = override_get_db
    monkeypatch.setattr(analyzer, "analyze_with_fallback", analyze_with_rules)
    transport = httpx.ASGITransport(app=app)

    try:
        async with httpx.AsyncClient(
            transport=transport, base_url="http://testserver"
        ) as client:
            task_response = await client.post(
                "/tasks", json={"topic": "Tesla reputation risk"}
            )
            assert task_response.status_code == 201
            task_id = task_response.json()["id"]

            first_run = await client.post(f"/tasks/{task_id}/run?source=fixture")
            assert first_run.status_code == 200
            assert first_run.json()["fetched_articles"] == 20
            assert first_run.json()["new_results"] == 20
            assert first_run.json()["created_alerts"] > 0
            assert first_run.json()["workflow_run_id"]
            workflow_run_id = first_run.json()["workflow_run_id"]

            workflow_runs_response = await client.get(
                f"/tasks/{task_id}/workflow-runs"
            )
            assert workflow_runs_response.status_code == 200
            assert workflow_runs_response.json()[0]["id"] == workflow_run_id

            workflow_detail_response = await client.get(
                f"/workflow-runs/{workflow_run_id}"
            )
            assert workflow_detail_response.status_code == 200
            assert any(
                event["stage"] == "fetch"
                for event in workflow_detail_response.json()["events"]
            )

            results_response = await client.get(
                f"/tasks/{task_id}/results?limit=3&offset=1"
            )
            assert results_response.status_code == 200
            results = results_response.json()
            assert len(results) == 3
            assert all(result["task_id"] == task_id for result in results)
            assert all(result["content"] for result in results)
            assert all("should_alert" in result["analysis"] for result in results)
            assert all("summary" in result["analysis"] for result in results)
            assert all("evidence" in result["analysis"] for result in results)

            monkeypatch.setattr(judges, "get_judge", lambda: FakeJudge())
            judge_response = await client.post(f"/judges/results/{results[0]['id']}")
            assert judge_response.status_code == 200
            assert judge_response.json()["total_tokens"] == 9

            workflow_after_judge = await client.get(
                f"/workflow-runs/{workflow_run_id}"
            )
            assert any(
                event["stage"] == "judge" and event["message"] == "judge completed"
                for event in workflow_after_judge.json()["events"]
            )

            invalid_page = await client.get(f"/tasks/{task_id}/results?limit=101")
            assert invalid_page.status_code == 422

            alerts_response = await client.get("/alerts")
            assert alerts_response.status_code == 200
            assert len(alerts_response.json()) == first_run.json()["created_alerts"]

            repeated_run = await client.post(f"/tasks/{task_id}/run?source=fixture")
            assert repeated_run.status_code == 200
            repeated_payload = repeated_run.json()
            assert repeated_payload.pop("workflow_run_id")
            assert repeated_payload == {
                "fetched_articles": 20,
                "new_results": 0,
                "created_alerts": 0,
                "skipped_duplicates": 20,
                "analyzer": "not_run",
            }
    finally:
        app.dependency_overrides.clear()
        await database_engine.dispose()


@pytest.mark.anyio
async def test_agent_flow_enforces_precondition_and_exposes_trace_over_http(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    database_engine = create_database_engine("sqlite+aiosqlite:///:memory:")
    async with database_engine.begin() as connection:
        await connection.run_sync(Base.metadata.create_all)
    session_factory = async_sessionmaker(database_engine, expire_on_commit=False)

    async def override_get_db() -> AsyncIterator[AsyncSession]:
        async with session_factory() as session:
            yield session

    async def analyze_with_rules(
        title: str, content: str, **_: object
    ) -> SentimentAnalysis:
        return RuleBasedSentimentAnalyzer().analyze(title, content)

    scripted_engine = ControlledReActEngine(
        ScriptedAgentModel(
            [FinalDecision(kind="final", summary="No new evidence requires an alert.")]
        )
    )
    monkeypatch.setattr(
        agents.ControlledReActEngine,
        "from_settings",
        classmethod(lambda cls: scripted_engine),
    )
    monkeypatch.setattr(analyzer, "analyze_with_fallback", analyze_with_rules)
    app.dependency_overrides[get_db] = override_get_db

    try:
        async with httpx.AsyncClient(
            transport=httpx.ASGITransport(app=app), base_url="http://testserver"
        ) as client:
            task_response = await client.post(
                "/tasks", json={"topic": "Tesla reputation risk"}
            )
            task_id = task_response.json()["id"]

            missing_traces = await client.get("/agents/tasks/missing-task/traces")
            assert missing_traces.status_code == 404

            before_analysis = await client.post(f"/agents/tasks/{task_id}/runs")
            assert before_analysis.status_code == 409

            analyzed = await client.post(f"/tasks/{task_id}/run?source=fixture")
            assert analyzed.status_code == 200

            agent_response = await client.post(f"/agents/tasks/{task_id}/runs")
            assert agent_response.status_code == 200
            run = agent_response.json()
            assert run["status"] == "completed"
            assert run["termination_reason"] == "final_answer"

            traces_response = await client.get(f"/agents/tasks/{task_id}/traces")
            assert traces_response.status_code == 200
            traces = traces_response.json()
            assert len(traces) == 1
            assert traces[0]["id"] == run["trace_id"]

            trace_response = await client.get(f"/agents/traces/{run['trace_id']}")
            assert trace_response.status_code == 200
            trace = trace_response.json()
            assert trace["status"] == "completed"
            assert len(trace["steps"]) == 1
            assert trace["input_data"]["correlation_id"] == analyzed.json()["workflow_run_id"]

            workflow_response = await client.get(
                f"/workflow-runs/{analyzed.json()['workflow_run_id']}"
            )
            assert any(
                event["stage"] == "agent" and event["data"]["trace_id"] == run["trace_id"]
                for event in workflow_response.json()["events"]
            )
    finally:
        app.dependency_overrides.clear()
        await database_engine.dispose()
