from typing import Any

from sqlalchemy import Boolean, ForeignKey, Integer, JSON, String
from sqlalchemy.orm import Mapped, mapped_column

from app.models.base import Base, TimestampedModel


class AnalysisJob(TimestampedModel, Base):
    __tablename__ = "analysis_jobs"

    task_id: Mapped[str] = mapped_column(ForeignKey("tasks.id"), index=True)
    source: Mapped[str] = mapped_column(String(32))
    create_alerts: Mapped[bool] = mapped_column(Boolean, default=True)
    status: Mapped[str] = mapped_column(String(32), index=True, default="queued")
    attempts: Mapped[int] = mapped_column(Integer, default=0)
    max_attempts: Mapped[int] = mapped_column(Integer, default=3)
    idempotency_key: Mapped[str | None] = mapped_column(String(255), unique=True, nullable=True)
    result: Mapped[dict[str, Any] | None] = mapped_column(JSON, nullable=True)
    error_message: Mapped[str | None] = mapped_column(String(500), nullable=True)

    @property
    def correlation_id(self) -> str | None:
        return self.id
