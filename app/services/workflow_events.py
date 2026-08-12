import logging
from typing import Any

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.models import WorkflowEvent, WorkflowRun

logger = logging.getLogger(__name__)


async def record_workflow_event(
    session: AsyncSession,
    run: WorkflowRun,
    stage: str,
    message: str,
    *,
    level: str = "info",
    result_id: str | None = None,
    data: dict[str, Any] | None = None,
    duration_ms: int | None = None,
) -> None:
    session.add(
        WorkflowEvent(
            run_id=run.id,
            task_id=run.task_id,
            result_id=result_id,
            stage=stage,
            level=level,
            message=message,
            data=data,
            duration_ms=duration_ms,
        )
    )
    await session.flush()
    logger.log(
        logging.ERROR if level == "error" else logging.INFO,
        "workflow_event",
        extra={
            "correlation_id": run.id,
            "task_id": run.task_id,
            "stage": stage,
            "event_data": data,
        },
    )


async def find_latest_run_for_result(
    session: AsyncSession, result_id: str
) -> WorkflowRun | None:
    return await session.scalar(
        select(WorkflowRun)
        .join(WorkflowEvent, WorkflowEvent.run_id == WorkflowRun.id)
        .where(WorkflowEvent.result_id == result_id)
        .order_by(WorkflowEvent.created_at.desc())
        .limit(1)
    )


async def find_latest_run_for_task(
    session: AsyncSession, task_id: str
) -> WorkflowRun | None:
    return await session.scalar(
        select(WorkflowRun)
        .where(WorkflowRun.task_id == task_id)
        .order_by(WorkflowRun.created_at.desc())
        .limit(1)
    )
