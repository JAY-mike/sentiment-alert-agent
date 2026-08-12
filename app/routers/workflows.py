from fastapi import APIRouter, Depends, HTTPException
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.database import get_db
from app.models import Task, WorkflowEvent, WorkflowRun
from app.schemas import WorkflowEventResponse, WorkflowRunDetailResponse, WorkflowRunResponse

router = APIRouter(tags=["workflow-runs"])


@router.get(
    "/tasks/{task_id}/workflow-runs", response_model=list[WorkflowRunResponse]
)
async def list_workflow_runs(
    task_id: str, db: AsyncSession = Depends(get_db)
) -> list[WorkflowRun]:
    task = await db.get(Task, task_id)
    if task is None:
        raise HTTPException(status_code=404, detail="task not found")
    return list(
        (
            await db.scalars(
                select(WorkflowRun)
                .where(WorkflowRun.task_id == task.id)
                .order_by(WorkflowRun.created_at.desc())
            )
        ).all()
    )


@router.get("/workflow-runs/{run_id}", response_model=WorkflowRunDetailResponse)
async def get_workflow_run(
    run_id: str, db: AsyncSession = Depends(get_db)
) -> WorkflowRunDetailResponse:
    run = await db.get(WorkflowRun, run_id)
    if run is None:
        raise HTTPException(status_code=404, detail="workflow run not found")
    events = list(
        (
            await db.scalars(
                select(WorkflowEvent)
                .where(WorkflowEvent.run_id == run.id)
                .order_by(WorkflowEvent.created_at.asc())
            )
        ).all()
    )
    return WorkflowRunDetailResponse(
        **WorkflowRunResponse.model_validate(run).model_dump(),
        events=[WorkflowEventResponse.model_validate(event) for event in events],
    )
