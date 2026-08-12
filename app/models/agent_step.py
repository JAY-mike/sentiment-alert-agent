from typing import Any

from sqlalchemy import ForeignKey, JSON, Integer, String
from sqlalchemy.orm import Mapped, mapped_column

from app.models.base import Base, TimestampedModel


class AgentStep(TimestampedModel, Base):
    __tablename__ = "agent_steps"

    trace_id: Mapped[str] = mapped_column(ForeignKey("agent_traces.id"), index=True)
    step_number: Mapped[int] = mapped_column(Integer)
    tool_name: Mapped[str | None] = mapped_column(String(128), nullable=True)
    input_data: Mapped[dict[str, Any] | None] = mapped_column(JSON, nullable=True)
    output_data: Mapped[dict[str, Any] | None] = mapped_column(JSON, nullable=True)
    duration_ms: Mapped[int | None] = mapped_column(Integer, nullable=True)
    error_message: Mapped[str | None] = mapped_column(String(500), nullable=True)
