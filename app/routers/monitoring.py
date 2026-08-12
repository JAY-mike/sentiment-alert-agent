from datetime import datetime, timezone

from fastapi import APIRouter, Depends, HTTPException
from fastapi.responses import PlainTextResponse
from sqlalchemy import func, or_, select, text
from sqlalchemy.exc import SQLAlchemyError
from sqlalchemy.ext.asyncio import AsyncSession

from app.database import get_db
from app.models import AnalysisJob, NotificationDelivery, Task, WorkflowRun

router = APIRouter(tags=["monitoring"])


async def _status_counts(session: AsyncSession, model: type) -> dict[str, int]:
    rows = (await session.execute(select(model.status, func.count()).group_by(model.status))).all()
    return {status: count for status, count in rows}


def _escape_label(value: str) -> str:
    return value.replace("\\", "\\\\").replace('"', '\\"')


@router.get("/ready")
async def readiness_check(db: AsyncSession = Depends(get_db)) -> dict[str, str]:
    try:
        await db.execute(select(1))
        migration_version = await db.scalar(text("SELECT version_num FROM alembic_version"))
    except SQLAlchemyError as error:
        raise HTTPException(status_code=503, detail="database is not ready") from error
    if migration_version is None:
        raise HTTPException(status_code=503, detail="database migration is not ready")
    return {"status": "ready", "database": "ok", "migration_version": migration_version}


@router.get("/metrics", response_class=PlainTextResponse)
async def metrics(db: AsyncSession = Depends(get_db)) -> str:
    try:
        task_count = await db.scalar(select(func.count()).select_from(Task)) or 0
        active_task_count = await db.scalar(
            select(func.count()).select_from(Task).where(Task.is_active.is_(True))
        ) or 0
        workflow_counts = await _status_counts(db, WorkflowRun)
        job_counts = await _status_counts(db, AnalysisJob)
        notification_counts = await _status_counts(db, NotificationDelivery)
        now = datetime.now(timezone.utc)
        overdue_notifications = await db.scalar(
            select(func.count())
            .select_from(NotificationDelivery)
            .where(
                NotificationDelivery.status == "pending",
                or_(
                    NotificationDelivery.next_attempt_at.is_(None),
                    NotificationDelivery.next_attempt_at <= now,
                ),
            )
        ) or 0
    except SQLAlchemyError as error:
        raise HTTPException(status_code=503, detail="metrics database query failed") from error

    lines = [
        "# HELP ai_sentiment_database_ready Database query availability.",
        "# TYPE ai_sentiment_database_ready gauge",
        "ai_sentiment_database_ready 1",
        "# HELP ai_sentiment_tasks Total monitoring tasks.",
        "# TYPE ai_sentiment_tasks gauge",
        f'ai_sentiment_tasks{{state="all"}} {task_count}',
        f'ai_sentiment_tasks{{state="active"}} {active_task_count}',
        "# HELP ai_sentiment_workflow_runs Workflow runs by status.",
        "# TYPE ai_sentiment_workflow_runs gauge",
        "# HELP ai_sentiment_analysis_jobs Analysis jobs by status.",
        "# TYPE ai_sentiment_analysis_jobs gauge",
        "# HELP ai_sentiment_notification_deliveries Email deliveries by status.",
        "# TYPE ai_sentiment_notification_deliveries gauge",
    ]
    lines.extend(
        f'ai_sentiment_workflow_runs{{status="{_escape_label(status)}"}} {count}'
        for status, count in sorted(workflow_counts.items())
    )
    lines.extend(
        f'ai_sentiment_analysis_jobs{{status="{_escape_label(status)}"}} {count}'
        for status, count in sorted(job_counts.items())
    )
    lines.extend(
        f'ai_sentiment_notification_deliveries{{status="{_escape_label(status)}"}} {count}'
        for status, count in sorted(notification_counts.items())
    )
    lines.extend(
        [
            "# HELP ai_sentiment_notification_due_pending Pending email deliveries ready to retry.",
            "# TYPE ai_sentiment_notification_due_pending gauge",
            f"ai_sentiment_notification_due_pending {overdue_notifications}",
        ]
    )
    return "\n".join(lines) + "\n"
