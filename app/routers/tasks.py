from typing import Annotated, Literal

from fastapi import APIRouter, Depends, HTTPException, Query, status
from sqlalchemy import select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from app.database import get_db
from app.models import Result, Task
from app.schemas import ResultResponse, RunTaskResponse, TaskCreate, TaskResponse
from app.services.analyzer import analyze_task

router = APIRouter(prefix="/tasks", tags=["tasks"])


@router.post("", response_model=TaskResponse, status_code=status.HTTP_201_CREATED)
async def create_task(payload: TaskCreate, db: AsyncSession = Depends(get_db)) -> Task:
    task = Task(topic=payload.topic)
    db.add(task)
    try:
        await db.commit()
    except IntegrityError as error:
        await db.rollback()
        raise HTTPException(status_code=409, detail="topic already exists") from error
    await db.refresh(task)
    return task


@router.get("", response_model=list[TaskResponse])
async def list_tasks(db: AsyncSession = Depends(get_db)) -> list[Task]:
    return list((await db.scalars(select(Task).order_by(Task.created_at.desc()))).all())


@router.get("/{task_id}/results", response_model=list[ResultResponse])
async def list_task_results(
    task_id: str,
    limit: Annotated[int, Query(ge=1, le=100)] = 20,
    offset: Annotated[int, Query(ge=0)] = 0,
    db: AsyncSession = Depends(get_db),
) -> list[Result]:
    task = await db.get(Task, task_id)
    if task is None:
        raise HTTPException(status_code=404, detail="task not found")
    return list(
        (
            await db.scalars(
                select(Result)
                .where(Result.task_id == task.id)
                .order_by(Result.created_at.desc())
                .limit(limit)
                .offset(offset)
            )
        ).all()
    )


@router.post("/{task_id}/run", response_model=RunTaskResponse)
async def run_task(
    task_id: str,
    source: Literal["fixture", "rss", "gnews"] = "fixture",
    create_alerts: bool = True,
    analyzer_mode: Literal["auto", "rules"] = "auto",
    db: AsyncSession = Depends(get_db),
) -> RunTaskResponse:
    task = await db.get(Task, task_id)
    if task is None:
        raise HTTPException(status_code=404, detail="task not found")
    if not task.is_active:
        raise HTTPException(status_code=409, detail="task is inactive")

    run = await analyze_task(
        db, task, source, create_alerts=create_alerts, analyzer_mode=analyzer_mode
    )
    return RunTaskResponse(**run.__dict__)
