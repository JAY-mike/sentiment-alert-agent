from typing import Any

from sqlalchemy import ForeignKey, JSON, String, Text, UniqueConstraint
from sqlalchemy.orm import Mapped, mapped_column

from app.models.base import Base, TimestampedModel


class Result(TimestampedModel, Base):
    __tablename__ = "results"
    __table_args__ = (UniqueConstraint("task_id", "source_url", name="uq_result_task_source"),)

    task_id: Mapped[str] = mapped_column(ForeignKey("tasks.id"), index=True)
    source_url: Mapped[str] = mapped_column(String(512))
    title: Mapped[str] = mapped_column(String(500))
    content: Mapped[str] = mapped_column(Text)
    analysis: Mapped[dict[str, Any] | None] = mapped_column(JSON, nullable=True)
