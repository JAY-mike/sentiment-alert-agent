import json
from time import perf_counter

import httpx
from fastapi import APIRouter, Depends, HTTPException
from sqlalchemy.ext.asyncio import AsyncSession

from app.database import get_db
from app.models import Result
from app.schemas import JudgeResponse
from app.services.judge import get_judge
from app.services.workflow_events import find_latest_run_for_result, record_workflow_event

router = APIRouter(prefix="/judges", tags=["judges"])


@router.post("/results/{result_id}", response_model=JudgeResponse)
async def judge_result(result_id: str, db: AsyncSession = Depends(get_db)) -> JudgeResponse:
    result = await db.get(Result, result_id)
    if result is None:
        raise HTTPException(status_code=404, detail="result not found")
    if result.analysis is None:
        raise HTTPException(status_code=409, detail="result has not been analyzed")
    workflow_run = await find_latest_run_for_result(db, result.id)
    started_at = perf_counter()
    try:
        if workflow_run is not None:
            await record_workflow_event(
                db, workflow_run, "judge", "judge started", result_id=result.id
            )
        verdict = await get_judge().judge(result)
    except RuntimeError as error:
        if workflow_run is not None:
            await record_workflow_event(
                db,
                workflow_run,
                "judge",
                "judge failed",
                level="error",
                result_id=result.id,
                data={"error_type": type(error).__name__, "error": str(error)[:500]},
                duration_ms=int((perf_counter() - started_at) * 1000),
            )
            await db.commit()
        raise HTTPException(status_code=503, detail=str(error)) from error
    except (httpx.HTTPError, KeyError, TypeError, ValueError, json.JSONDecodeError) as error:
        if workflow_run is not None:
            await record_workflow_event(
                db,
                workflow_run,
                "judge",
                "judge failed",
                level="error",
                result_id=result.id,
                data={"error_type": type(error).__name__, "error": str(error)[:500]},
                duration_ms=int((perf_counter() - started_at) * 1000),
            )
            await db.commit()
        raise HTTPException(status_code=502, detail="LLM Judge request failed") from error
    if workflow_run is not None:
        await record_workflow_event(
            db,
            workflow_run,
            "judge",
            "judge completed",
            result_id=result.id,
            data={
                "verdict": verdict.verdict,
                "decision_score": verdict.decision_score,
                "evidence_score": verdict.evidence_score,
                "model": verdict.judge_model,
                "total_tokens": verdict.total_tokens,
            },
            duration_ms=int((perf_counter() - started_at) * 1000),
        )
        await db.commit()
    return JudgeResponse(result_id=result.id, **verdict.__dict__)
