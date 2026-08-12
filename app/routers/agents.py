from typing import Literal

from fastapi import APIRouter, Depends, HTTPException, status
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.agent.engine import AgentModelUnavailable, ControlledReActEngine
from app.agent.langgraph_engine import LangGraphAgentEngine
from app.config import get_settings
from app.database import get_db
from app.models import AgentStep, AgentTrace, Result, Task
from app.schemas import (
    AgentRunResponse,
    AgentStepResponse,
    AgentTraceResponse,
    AgentTraceSummaryResponse,
)
from app.services.workflow_events import find_latest_run_for_task, record_workflow_event

router = APIRouter(prefix="/agents", tags=["agents"])


@router.post("/tasks/{task_id}/runs", response_model=AgentRunResponse)
async def run_agent(
    task_id: str,
    engine: Literal["manual", "langgraph"] = "manual",
    db: AsyncSession = Depends(get_db),
) -> AgentRunResponse:
    task = await db.get(Task, task_id)
    if task is None:
        raise HTTPException(status_code=404, detail="task not found")
    has_results = await db.scalar(select(Result.id).where(Result.task_id == task.id).limit(1))
    if has_results is None:
        raise HTTPException(
            status_code=409, detail="run task analysis before starting the agent"
        )
    try:
        agent_engine = (
            ControlledReActEngine.from_settings()
            if engine == "manual"
            else LangGraphAgentEngine.from_settings()
        )
    except AgentModelUnavailable as error:
        raise HTTPException(status_code=503, detail=str(error)) from error
    agent_run = await agent_engine.run(db, task)
    workflow_run = await find_latest_run_for_task(db, task.id)
    if workflow_run is not None:
        trace = await db.get(AgentTrace, agent_run.trace_id)
        if trace is not None:
            trace.input_data = {
                **(trace.input_data or {}),
                "correlation_id": workflow_run.id,
            }
        await record_workflow_event(
            db,
            workflow_run,
            "agent",
            "agent run completed",
            result_id=None,
            data={
                "trace_id": agent_run.trace_id,
                "status": agent_run.status,
                "termination_reason": agent_run.termination_reason,
                "model": get_settings().llm_model,
                "total_tokens": agent_run.total_tokens,
            },
        )
        await db.commit()
    return AgentRunResponse(**agent_run.__dict__)


@router.get("/tasks/{task_id}/traces", response_model=list[AgentTraceSummaryResponse])
async def list_traces(
    task_id: str, db: AsyncSession = Depends(get_db)
) -> list[AgentTrace]:
    task = await db.get(Task, task_id)
    if task is None:
        raise HTTPException(status_code=404, detail="task not found")
    return list(
        (
            await db.scalars(
                select(AgentTrace)
                .where(AgentTrace.task_id == task_id)
                .order_by(AgentTrace.created_at.desc())
            )
        ).all()
    )


@router.get("/traces/{trace_id}", response_model=AgentTraceResponse)
async def get_trace(trace_id: str, db: AsyncSession = Depends(get_db)) -> AgentTraceResponse:
    trace = await db.get(AgentTrace, trace_id)
    if trace is None:
        raise HTTPException(status_code=404, detail="trace not found")
    steps = list(
        (
            await db.scalars(
                select(AgentStep)
                .where(AgentStep.trace_id == trace.id)
                .order_by(AgentStep.step_number)
            )
        ).all()
    )
    return AgentTraceResponse(
        **AgentTraceSummaryResponse.model_validate(trace).model_dump(),
        input_data=trace.input_data,
        steps=[AgentStepResponse.model_validate(step) for step in steps],
    )
