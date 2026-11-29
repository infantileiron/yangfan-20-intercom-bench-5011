from datetime import datetime

from sqlalchemy import JSON, ForeignKey, Integer, String
from sqlalchemy.orm import Mapped, mapped_column

from src.models.base import Base, new_id, utcnow


class ErrorTable(Base):
    """Immutable version of the bench error table.

    A row is never edited.  ``BenchSetting`` points at the version currently in
    force, so signing can pin the exact table that was effective at that moment.
    """

    __tablename__ = "error_tables"
    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=new_id)
    version: Mapped[int] = mapped_column(Integer, unique=True)
    label: Mapped[str] = mapped_column(String(120))
    tolerances: Mapped[dict] = mapped_column(JSON)
    author: Mapped[str] = mapped_column(String(160))
    created_at: Mapped[datetime] = mapped_column(default=utcnow)


class BenchSetting(Base):
    """Single row (id=1) serializing error-table updates against sign-offs."""

    __tablename__ = "bench_settings"
    id: Mapped[int] = mapped_column(Integer, primary_key=True, default=1)
    error_table_id: Mapped[str | None] = mapped_column(ForeignKey("error_tables.id"), nullable=True)
