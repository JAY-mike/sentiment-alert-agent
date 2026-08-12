import pytest
from sqlalchemy.ext.asyncio import async_sessionmaker

from app.database import create_database_engine
from app.models import AnalysisJob, Base, Task
from app.services.analyzer import AnalysisRun
from scripts import run_analysis_worker


class FakeWorkerQueue:
    def __init__(self) -> None:
        self.enqueued: list[str] = []
        self.dead_letters: list[tuple[str, str]] = []

    async def enqueue(self, job_id: str) -> None:
        self.enqueued.append(job_id)

    async def send_to_dead_letter(self, job_id: str, error_message: str) -> None:
        self.dead_letters.append((job_id, error_message))


async def make_job(job_id: str, max_attempts: int = 3):
    engine = create_database_engine("sqlite+aiosqlite:///:memory:")
    async with engine.begin() as connection:
        await connection.run_sync(Base.metadata.create_all)
    session_factory = async_sessionmaker(engine, expire_on_commit=False)
    async with session_factory() as session:
        task = Task(id=f"task-{job_id}", topic="Tesla")
        session.add(task)
        await session.flush()
        job = AnalysisJob(
            id=job_id,
            task_id=task.id,
            source="fixture",
            create_alerts=True,
            max_attempts=max_attempts,
        )
        session.add(job)
        await session.commit()
    return engine, session_factory


@pytest.mark.anyio
async def test_worker_completes_job_and_persists_analysis_result(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    engine, session_factory = await make_job("job-success")

    async def successful_analysis(*_, **__) -> AnalysisRun:
        return AnalysisRun("workflow-success", 20, 20, 10, 0, "rule_based")

    monkeypatch.setattr(run_analysis_worker, "SessionLocal", session_factory)
    monkeypatch.setattr(run_analysis_worker, "analyze_task", successful_analysis)
    queue = FakeWorkerQueue()
    await run_analysis_worker.process_job(queue, "job-success")

    async with session_factory() as session:
        job = await session.get(AnalysisJob, "job-success")
    assert job is not None
    assert job.status == "completed"
    assert job.attempts == 1
    assert job.result == {
        "workflow_run_id": "workflow-success",
        "fetched_articles": 20,
        "new_results": 20,
        "created_alerts": 10,
        "skipped_duplicates": 0,
        "analyzer": "rule_based",
    }
    await engine.dispose()


@pytest.mark.anyio
async def test_worker_retries_then_sends_last_failure_to_dead_letter(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    engine, session_factory = await make_job("job-failure", max_attempts=2)

    async def failed_analysis(*_, **__) -> AnalysisRun:
        raise RuntimeError("upstream unavailable")

    monkeypatch.setattr(run_analysis_worker, "SessionLocal", session_factory)
    monkeypatch.setattr(run_analysis_worker, "analyze_task", failed_analysis)
    queue = FakeWorkerQueue()

    await run_analysis_worker.process_job(queue, "job-failure")
    async with session_factory() as session:
        retried_job = await session.get(AnalysisJob, "job-failure")
    assert retried_job is not None
    assert retried_job.status == "queued"
    assert retried_job.attempts == 1
    assert queue.enqueued == ["job-failure"]

    await run_analysis_worker.process_job(queue, "job-failure")
    async with session_factory() as session:
        failed_job = await session.get(AnalysisJob, "job-failure")
    assert failed_job is not None
    assert failed_job.status == "failed"
    assert failed_job.attempts == 2
    assert queue.dead_letters == [("job-failure", "upstream unavailable")]
    await engine.dispose()
