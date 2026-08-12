from typing import Annotated, Any, Literal

from pydantic import BaseModel, Field, TypeAdapter


class ToolDecision(BaseModel):
    kind: Literal["tool"]
    tool_name: str = Field(min_length=1, max_length=128)
    arguments: dict[str, Any]


class FinalDecision(BaseModel):
    kind: Literal["final"]
    summary: str = Field(min_length=1, max_length=1000)


AgentDecision = Annotated[ToolDecision | FinalDecision, Field(discriminator="kind")]
agent_decision_adapter = TypeAdapter(AgentDecision)


class ModelDecisionResponse(BaseModel):
    decision: AgentDecision
    total_tokens: int = Field(ge=0)
    raw_content: str


class SearchNewsInput(BaseModel):
    query: str = Field(min_length=1, max_length=200)
    limit: int = Field(default=5, ge=1, le=10)


class RetrieveContextInput(BaseModel):
    query: str = Field(min_length=1, max_length=200)
    limit: int = Field(default=3, ge=1, le=5)


class VerifyEventInput(BaseModel):
    result_id: str = Field(min_length=1)


class CreateAlertInput(BaseModel):
    result_id: str = Field(min_length=1)
    summary: str = Field(min_length=1, max_length=500)
    evidence: str = Field(min_length=1, max_length=500)
