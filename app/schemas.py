from datetime import datetime
from typing import Any

from pydantic import BaseModel, ConfigDict, Field, field_validator


class TaskCreate(BaseModel):
    topic: str = Field(min_length=2, max_length=255)

    @field_validator("topic")
    @classmethod
    def strip_topic(cls, value: str) -> str:
        stripped = value.strip()
        if len(stripped) < 2:
            raise ValueError("topic must contain at least two non-space characters")
        return stripped


class TaskResponse(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: str
    topic: str
    is_active: bool
    created_at: datetime


class AlertResponse(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: str
    result_id: str
    risk_level: str
    summary: str
    evidence: str
    is_read: bool
    created_at: datetime


class NotificationDeliveryResponse(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: str
    workflow_run_id: str
    result_id: str
    channel: str
    recipient: str
    subject: str
    status: str
    attempts: int
    max_attempts: int
    error_message: str | None
    sent_at: datetime | None
    created_at: datetime
    updated_at: datetime


class ResultResponse(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: str
    task_id: str
    source_url: str
    title: str
    content: str
    analysis: dict[str, Any] | None
    created_at: datetime


class RunTaskResponse(BaseModel):
    workflow_run_id: str
    fetched_articles: int
    new_results: int
    created_alerts: int
    skipped_duplicates: int
    analyzer: str


class AnalysisJobResponse(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: str
    correlation_id: str | None
    task_id: str
    source: str
    create_alerts: bool
    status: str
    attempts: int
    max_attempts: int
    result: dict[str, Any] | None
    error_message: str | None
    created_at: datetime
    updated_at: datetime


class AgentRunResponse(BaseModel):
    trace_id: str
    status: str
    termination_reason: str
    total_tokens: int
    summary: str | None


class JudgeResponse(BaseModel):
    result_id: str
    verdict: str
    decision_score: int
    evidence_score: int
    evidence_is_exact: bool
    reasoning: str
    judge_model: str
    total_tokens: int | None


class WorkflowEventResponse(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: str
    correlation_id: str
    result_id: str | None
    stage: str
    level: str
    message: str
    data: dict[str, Any] | None
    duration_ms: int | None
    created_at: datetime


class WorkflowRunResponse(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: str
    correlation_id: str
    task_id: str
    source: str
    analyzer_mode: str
    status: str
    fetched_articles: int
    new_results: int
    created_alerts: int
    error_message: str | None
    created_at: datetime
    completed_at: datetime | None


class WorkflowRunDetailResponse(WorkflowRunResponse):
    events: list[WorkflowEventResponse]


class AgentStepResponse(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    step_number: int
    tool_name: str | None
    input_data: dict[str, Any] | None
    output_data: dict[str, Any] | None
    duration_ms: int | None
    error_message: str | None
    created_at: datetime


class AgentTraceSummaryResponse(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: str
    task_id: str
    status: str
    termination_reason: str | None
    created_at: datetime


class AgentTraceResponse(AgentTraceSummaryResponse):
    input_data: dict[str, Any]
    steps: list[AgentStepResponse]
