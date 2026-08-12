from collections.abc import AsyncIterator

import httpx
import pytest
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from app.database import create_database_engine, get_db
from app.main import app
from app.models import AnalysisJob, Base, Task, WorkflowRun
from app.routers import analysis_jobs


class FakeQueue:
    def __init__(self) -> None:
        self.enqueued: list[str] = []
        self.closed = False

    async def enqueue(self, job_id: str) -> None:
        self.enqueued.append(job_id)

    async def close(self) -> None:
        self.closed = True


@pytest.mark.anyio
async def test_async_analysis_job_is_enqueued_once_for_an_idempotency_key(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    database_engine = create_database_engine("sqlite+aiosqlite:///:memory:")
    async with database_engine.begin() as connection:
        await connection.run_sync(Base.metadata.create_all)
    session_factory = async_sessionmaker(database_engine, expire_on_commit=False)

    async def override_get_db() -> AsyncIterator[AsyncSession]:
        async with session_factory() as session:
            yield session

    queue = FakeQueue()
    app.dependency_overrides[get_db] = override_get_db
    monkeypatch.setattr(analysis_jobs, "get_stream_queue", lambda: queue)

    try:
        async with httpx.AsyncClient(
            transport=httpx.ASGITransport(app=app), base_url="http://testserver"
        ) as client:
            task_response = await client.post("/tasks", json={"topic": "Tesla risk"})
            task_id = task_response.json()["id"]
            headers = {"Idempotency-Key": "job-001"}

            first_response = await client.post(
                f"/tasks/{task_id}/analysis-jobs?source=fixture", headers=headers
            )
            second_response = await client.post(
                f"/tasks/{task_id}/analysis-jobs?source=fixture", headers=headers
            )

        assert first_response.status_code == 202
        assert second_response.status_code == 202
        assert first_response.json()["id"] == second_response.json()["id"]
        assert first_response.json()["status"] == "queued"
        assert first_response.json()["correlation_id"] == first_response.json()["id"]
        assert queue.enqueued == [first_response.json()["id"]]
        assert queue.closed is True
    finally:
        app.dependency_overrides.clear()
        await database_engine.dispose()


@pytest.mark.anyio
async def test_queue_configuration_error_marks_job_as_enqueue_failed(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    database_engine = create_database_engine("sqlite+aiosqlite:///:memory:")
    async with database_engine.begin() as connection:
        await connection.run_sync(Base.metadata.create_all)
    session_factory = async_sessionmaker(database_engine, expire_on_commit=False)

    async def override_get_db() -> AsyncIterator[AsyncSession]:
        async with session_factory() as session:
            yield session

    async with session_factory() as session:
        session.add(Task(id="queue-task", topic="Queue test"))
        await session.commit()

    app.dependency_overrides[get_db] = override_get_db
    monkeypatch.setattr(
        analysis_jobs,
        "get_stream_queue",
        lambda: (_ for _ in ()).throw(RuntimeError("REDIS_URL is not configured")),
    )
    try:
        async with httpx.AsyncClient(
            transport=httpx.ASGITransport(app=app), base_url="http://testserver"
        ) as client:
            response = await client.post("/tasks/queue-task/analysis-jobs")
            assert response.status_code == 503

        async with session_factory() as session:
            job = await session.scalar(
                select(AnalysisJob).where(AnalysisJob.task_id == "queue-task")
            )
            workflow = await session.get(WorkflowRun, job.id if job else "missing")
        assert job is not None
        assert job.status == "enqueue_failed"
        assert workflow is not None
        assert workflow.status == "failed"
    finally:
        app.dependency_overrides.clear()
        await database_engine.dispose()
