from typing import Literal

from fastapi import APIRouter, Depends, Header, HTTPException, status
from sqlalchemy import select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from app.config import get_settings
from app.database import get_db
from app.models import AnalysisJob, Task, WorkflowRun
from app.schemas import AnalysisJobResponse
from app.services.stream_queue import get_stream_queue
from app.services.workflow_events import record_workflow_event

router = APIRouter(tags=["analysis-jobs"])


@router.post(
    "/tasks/{task_id}/analysis-jobs",
    response_model=AnalysisJobResponse,
    status_code=status.HTTP_202_ACCEPTED,
)
async def create_analysis_job(
    task_id: str,
    source: Literal["fixture", "rss", "gnews"] = "fixture",
    create_alerts: bool = True,
    idempotency_key: str | None = Header(default=None, alias="Idempotency-Key"),
    db: AsyncSession = Depends(get_db),
) -> AnalysisJob:
    task = await db.get(Task, task_id)
    if task is None:
        raise HTTPException(status_code=404, detail="task not found")
    if not task.is_active:
        raise HTTPException(status_code=409, detail="task is inactive")

    if idempotency_key:
        existing = await db.scalar(
            select(AnalysisJob).where(AnalysisJob.idempotency_key == idempotency_key)
        )
        if existing is not None:
            return existing

    job = AnalysisJob(
        task_id=task.id,
        source=source,
        create_alerts=create_alerts,
        max_attempts=get_settings().analysis_job_max_attempts,
        idempotency_key=idempotency_key,
    )
    db.add(job)
    try:
        await db.commit()
    except IntegrityError as error:
        await db.rollback()
        existing = await db.scalar(
            select(AnalysisJob).where(AnalysisJob.idempotency_key == idempotency_key)
        )
        if existing is not None:
            return existing
        raise HTTPException(status_code=409, detail="duplicate idempotency key") from error
    await db.refresh(job)
    workflow_run = WorkflowRun(
        id=job.id,
        task_id=task.id,
        source=source,
        analyzer_mode="auto",
        status="queued",
    )
    db.add(workflow_run)
    await db.flush()
    await record_workflow_event(
        db,
        workflow_run,
        "async_job",
        "async analysis job queued",
        data={"job_id": job.id},
    )
    await db.commit()

    try:
        queue = get_stream_queue()
    except RuntimeError as error:
        job.status = "enqueue_failed"
        job.error_message = str(error)[:500]
        workflow_run.status = "failed"
        workflow_run.error_message = job.error_message
        await db.commit()
        raise HTTPException(status_code=503, detail="analysis queue is unavailable") from error
    try:
        await queue.enqueue(job.id)
    except Exception as error:
        job.status = "enqueue_failed"
        job.error_message = str(error)[:500]
        workflow_run.status = "failed"
        workflow_run.error_message = job.error_message
        await db.commit()
        raise HTTPException(status_code=503, detail="analysis queue is unavailable") from error
    finally:
        await queue.close()
    return job


@router.get("/analysis-jobs/{job_id}", response_model=AnalysisJobResponse)
async def get_analysis_job(job_id: str, db: AsyncSession = Depends(get_db)) -> AnalysisJob:
    job = await db.get(AnalysisJob, job_id)
    if job is None:
        raise HTTPException(status_code=404, detail="analysis job not found")
    return job
