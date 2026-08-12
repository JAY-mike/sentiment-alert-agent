from datetime import datetime

from sqlalchemy import DateTime, ForeignKey, Integer, String
from sqlalchemy.orm import Mapped, mapped_column

from app.models.base import Base, TimestampedModel


class WorkflowRun(TimestampedModel, Base):
    __tablename__ = "workflow_runs"

    task_id: Mapped[str] = mapped_column(ForeignKey("tasks.id"), index=True)
    source: Mapped[str] = mapped_column(String(32))
    analyzer_mode: Mapped[str] = mapped_column(String(32))
    status: Mapped[str] = mapped_column(String(32), index=True, default="running")
    fetched_articles: Mapped[int] = mapped_column(Integer, default=0)
    new_results: Mapped[int] = mapped_column(Integer, default=0)
    created_alerts: Mapped[int] = mapped_column(Integer, default=0)
    error_message: Mapped[str | None] = mapped_column(String(500), nullable=True)
    completed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)

    @property
    def correlation_id(self) -> str:
        return self.id
