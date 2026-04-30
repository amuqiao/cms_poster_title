import uuid
from datetime import datetime

from sqlalchemy import DateTime, Float, ForeignKey, Integer, String, Text, func
from sqlalchemy.dialects.postgresql import UUID
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.core.database import Base


class TitleGenJob(Base):
    __tablename__ = "title_gen_jobs"

    task_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("tasks.id", ondelete="CASCADE"), primary_key=True
    )
    style_upload_id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), ForeignKey("uploads.id"), nullable=False)
    poster_upload_id: Mapped[uuid.UUID | None] = mapped_column(UUID(as_uuid=True), ForeignKey("uploads.id"), nullable=True)
    target_text: Mapped[str] = mapped_column(Text, nullable=False)
    language: Mapped[str] = mapped_column(String(20), nullable=False)
    extra_prompt: Mapped[str] = mapped_column(Text, default="")
    highlighted_words: Mapped[str] = mapped_column(Text, default="")
    model: Mapped[str] = mapped_column(String(100), default="dall-e-3")
    batch_size: Mapped[int] = mapped_column(Integer, default=1)
    title_width_ratio: Mapped[float] = mapped_column(Float, default=0.88)
    title_bottom_offset_ratio: Mapped[float] = mapped_column(Float, default=0.10)
    assembled_prompt: Mapped[str | None] = mapped_column(Text, nullable=True)

    task: Mapped["Task"] = relationship(back_populates="title_gen_job")  # type: ignore[name-defined]
    results: Mapped[list["TitleGenResult"]] = relationship(back_populates="job", cascade="all, delete-orphan")


class TitleGenResult(Base):
    __tablename__ = "title_gen_results"

    id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    task_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("title_gen_jobs.task_id", ondelete="CASCADE"), nullable=False, index=True
    )
    result_type: Mapped[str] = mapped_column(String(20), nullable=False)
    image_path: Mapped[str] = mapped_column(String(500), nullable=False)
    order_index: Mapped[int] = mapped_column(Integer, default=0)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())

    job: Mapped["TitleGenJob"] = relationship(back_populates="results")


from app.models.task import Task  # noqa: E402
