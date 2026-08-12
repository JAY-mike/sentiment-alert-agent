from typing import Any

from sqlalchemy import ForeignKey, JSON, String
from sqlalchemy.orm import Mapped, mapped_column

from app.models.base import Base, TimestampedModel


class AgentTrace(TimestampedModel, Base):
    __tablename__ = "agent_traces"

    task_id: Mapped[str] = mapped_column(ForeignKey("tasks.id"), index=True)
    status: Mapped[str] = mapped_column(String(32), index=True)
    input_data: Mapped[dict[str, Any]] = mapped_column(JSON)
    termination_reason: Mapped[str | None] = mapped_column(String(128), nullable=True)
