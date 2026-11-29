from datetime import datetime

from sqlalchemy import JSON, ForeignKey, Integer, String, Text, UniqueConstraint
from sqlalchemy.orm import Mapped, mapped_column

from src.models.base import Base, new_id, utcnow


class Handoff(Base):
    """Frozen release sheet.

    Every signature stores the error-table version effective at that moment and
    the per-sample score bounds computed with it, so the sheet can always be
    traced back to the table and the score limits that were applied.
    """

    __tablename__ = "handoffs"
    __table_args__ = (UniqueConstraint("run_id", name="one_handoff_per_run"),)
    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=new_id)
    run_id: Mapped[str] = mapped_column(ForeignKey("runs.id"), index=True)
    error_table_id: Mapped[str] = mapped_column(ForeignKey("error_tables.id"))
    error_table_version: Mapped[int] = mapped_column(Integer)
    error_table_label: Mapped[str] = mapped_column(String(120))
    threshold: Mapped[float]
    rows: Mapped[list] = mapped_column(JSON)
    reviewer: Mapped[str] = mapped_column(String(160))
    note: Mapped[str] = mapped_column(Text)
    created_at: Mapped[datetime] = mapped_column(default=utcnow)
