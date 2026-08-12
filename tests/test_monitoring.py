from collections.abc import AsyncIterator

import httpx
import pytest
from sqlalchemy import select, text
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from app.database import create_database_engine, get_db
from app.main import app
from app.models import AnalysisJob, Base, NotificationDelivery, Result, Task, WorkflowRun


@pytest.mark.anyio
async def test_readiness_and_metrics_expose_operational_state() -> None:
    database_engine = create_database_engine("sqlite+aiosqlite:///:memory:")
    async with database_engine.begin() as connection:
        await connection.run_sync(Base.metadata.create_all)
        await connection.execute(text("CREATE TABLE alembic_version (version_num VARCHAR(32) NOT NULL)"))
        await connection.execute(text("INSERT INTO alembic_version (version_num) VALUES ('0002_notification_retry')"))
    session_factory = async_sessionmaker(database_engine, expire_on_commit=False)

    async def override_get_db() -> AsyncIterator[AsyncSession]:
        async with session_factory() as session:
            yield session

    async with session_factory() as session:
        task = Task(topic="Monitoring test")
        session.add(task)
        await session.flush()
        run = WorkflowRun(task_id=task.id, source="fixture", analyzer_mode="rules", status="completed")
        session.add_all([run, AnalysisJob(task_id=task.id, source="fixture", status="queued")])
        result = Result(
            task_id=task.id,
            source_url="https://example.com/monitoring",
            title="Test",
            content="Test",
        )
        session.add(result)
        await session.flush()
        session.add(
            NotificationDelivery(
                workflow_run_id=(await session.scalar(select(WorkflowRun.id))),
                result_id=result.id,
                recipient="reviewer@example.com",
                subject="Test",
                body="Test",
                status="pending",
            )
        )
        await session.commit()

    app.dependency_overrides[get_db] = override_get_db
    try:
        async with httpx.AsyncClient(
            transport=httpx.ASGITransport(app=app), base_url="http://testserver"
        ) as client:
            ready_response = await client.get("/ready")
            metrics_response = await client.get("/metrics")

        assert ready_response.status_code == 200
        assert ready_response.json()["migration_version"] == "0002_notification_retry"
        assert metrics_response.status_code == 200
        assert 'ai_sentiment_workflow_runs{status="completed"} 1' in metrics_response.text
        assert 'ai_sentiment_analysis_jobs{status="queued"} 1' in metrics_response.text
        assert 'ai_sentiment_notification_deliveries{status="pending"} 1' in metrics_response.text
    finally:
        app.dependency_overrides.clear()
        await database_engine.dispose()
