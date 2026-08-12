from typing import Any

from sqlalchemy import ForeignKey, Integer, JSON, String, Text
from sqlalchemy.orm import Mapped, mapped_column

from app.models.base import Base, TimestampedModel


class WorkflowEvent(TimestampedModel, Base):
    __tablename__ = "workflow_events"

    run_id: Mapped[str] = mapped_column(ForeignKey("workflow_runs.id"), index=True)
    task_id: Mapped[str] = mapped_column(ForeignKey("tasks.id"), index=True)
    result_id: Mapped[str | None] = mapped_column(
        ForeignKey("results.id"), index=True, nullable=True
    )
    stage: Mapped[str] = mapped_column(String(64), index=True)
    level: Mapped[str] = mapped_column(String(16), default="info")
    message: Mapped[str] = mapped_column(Text)
    data: Mapped[dict[str, Any] | None] = mapped_column(JSON, nullable=True)
    duration_ms: Mapped[int | None] = mapped_column(Integer, nullable=True)

    @property
    def correlation_id(self) -> str:
        return self.run_id
