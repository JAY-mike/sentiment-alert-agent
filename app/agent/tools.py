from collections.abc import Awaitable, Callable
from dataclasses import dataclass, field
from typing import Any

from pydantic import BaseModel
from sqlalchemy import or_, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.agent.schemas import (
    CreateAlertInput,
    RetrieveContextInput,
    SearchNewsInput,
    VerifyEventInput,
)
from app.models import Alert, Result, Task
from app.services.knowledge import KeywordKnowledgeRetriever


@dataclass(frozen=True)
class ToolContext:
    session: AsyncSession
    task: Task
    verified_result_ids: set[str] = field(default_factory=set)


ToolHandler = Callable[[ToolContext, BaseModel], Awaitable[dict[str, Any]]]


@dataclass(frozen=True)
class AgentTool:
    name: str
    description: str
    input_model: type[BaseModel]
    handler: ToolHandler

    @property
    def schema(self) -> dict[str, Any]:
        return {
            "name": self.name,
            "description": self.description,
            "parameters": self.input_model.model_json_schema(),
        }

    async def execute(self, context: ToolContext, arguments: dict[str, Any]) -> dict[str, Any]:
        payload = self.input_model.model_validate(arguments)
        return await self.handler(context, payload)


async def _search_news(context: ToolContext, payload: BaseModel) -> dict[str, Any]:
    request = SearchNewsInput.model_validate(payload)
    pattern = f"%{request.query}%"
    statement = (
        select(Result)
        .where(
            Result.task_id == context.task.id,
            or_(Result.title.ilike(pattern), Result.content.ilike(pattern)),
        )
        .limit(request.limit)
    )
    results = (await context.session.scalars(statement)).all()
    return {
        "results": [
            {
                "result_id": result.id,
                "title": result.title,
                "source_url": result.source_url,
                "risk_level": (result.analysis or {}).get("risk_level"),
                "content_excerpt": result.content[:300],
            }
            for result in results
        ]
    }


async def _retrieve_context(context: ToolContext, payload: BaseModel) -> dict[str, Any]:
    request = RetrieveContextInput.model_validate(payload)
    snippets = KeywordKnowledgeRetriever().search(request.query, request.limit)
    return {
        "snippets": [
            {"source": item.source, "excerpt": item.excerpt, "score": item.score}
            for item in snippets
        ]
    }


async def _verify_event(context: ToolContext, payload: BaseModel) -> dict[str, Any]:
    request = VerifyEventInput.model_validate(payload)
    result = await context.session.get(Result, request.result_id)
    if result is None or result.task_id != context.task.id:
        raise ValueError("result does not belong to this task")
    context.verified_result_ids.add(result.id)
    return {
        "result_id": result.id,
        "title": result.title,
        "source_url": result.source_url,
        "content": result.content[:6000],
        "analysis": result.analysis,
    }


async def _create_alert(context: ToolContext, payload: BaseModel) -> dict[str, Any]:
    request = CreateAlertInput.model_validate(payload)
    result = await context.session.get(Result, request.result_id)
    if result is None or result.task_id != context.task.id:
        raise ValueError("result does not belong to this task")
    if result.id not in context.verified_result_ids:
        raise ValueError("result must be verified before creating an alert")

    existing = await context.session.scalar(
        select(Alert).where(Alert.result_id == result.id)
    )
    if existing is not None:
        return {"status": "already_exists", "alert_id": existing.id}

    analysis = result.analysis or {}
    if analysis.get("risk_level") not in {"medium", "high"}:
        return {"status": "rejected", "reason": "result is not medium or high risk"}

    source = f"{result.title}\n{result.content}"
    if request.evidence not in source:
        raise ValueError("alert evidence is not an exact source fragment")

    alert = Alert(
        result_id=result.id,
        risk_level=analysis["risk_level"],
        summary=request.summary,
        evidence=request.evidence,
        extra_info={"created_by": "agent"},
    )
    context.session.add(alert)
    await context.session.flush()
    return {"status": "created", "alert_id": alert.id}


def default_tools() -> tuple[AgentTool, ...]:
    return (
        AgentTool(
            name="search_news",
            description="Search analyzed news for the current monitoring task.",
            input_model=SearchNewsInput,
            handler=_search_news,
        ),
        AgentTool(
            name="retrieve_context",
            description="Retrieve internal alert and verification policy context.",
            input_model=RetrieveContextInput,
            handler=_retrieve_context,
        ),
        AgentTool(
            name="verify_event",
            description="Retrieve the full source and prior analysis for one search result.",
            input_model=VerifyEventInput,
            handler=_verify_event,
        ),
        AgentTool(
            name="create_alert",
            description="Create one evidence-backed alert for a verified result.",
            input_model=CreateAlertInput,
            handler=_create_alert,
        ),
    )
