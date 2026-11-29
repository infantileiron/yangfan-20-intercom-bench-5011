from fastapi import HTTPException
from sqlalchemy import func, select

from src.business.error_tables import DEFAULT_LABEL, DEFAULT_TOLERANCES, validate_tolerances
from src.config.settings import Session
from src.models.error_table import BenchSetting, ErrorTable
from src.services.audit import record


def view(table):
    return {
        "id": table.id, "version": table.version, "label": table.label,
        "tolerances": table.tolerances, "author": table.author,
        "created_at": table.created_at.replace(tzinfo=None).isoformat() if table.created_at else None,
    }


def setting(db, lock=False):
    """The single serialization row; ``lock`` serializes updates against sign-offs."""
    statement = select(BenchSetting).where(BenchSetting.id == 1)
    if lock:
        statement = statement.with_for_update()
    row = db.scalar(statement)
    if row is None:
        row = BenchSetting(id=1)
        db.add(row)
        db.flush()
    return row


def current(db, lock=False):
    row = setting(db, lock=lock)
    if row.error_table_id is None:
        table, _ = ensure_default(db)
        row.error_table_id = table.id
        db.flush()
    table = db.get(ErrorTable, row.error_table_id)
    if table is None:
        raise HTTPException(500, "误差表指针指向不存在的版本。")
    return table


def ensure_default(db):
    table = db.scalar(select(ErrorTable).order_by(ErrorTable.version.desc()).limit(1))
    if table is not None:
        return table, False
    table = ErrorTable(version=1, label=DEFAULT_LABEL, tolerances=DEFAULT_TOLERANCES, author="seed")
    db.add(table)
    db.flush()
    pointer = setting(db, lock=True)
    pointer.error_table_id = table.id
    db.flush()
    return table, True


def list_tables():
    with Session() as db:
        active = current(db)
        versions = db.scalars(select(ErrorTable).order_by(ErrorTable.version.desc()))
        return {
            "current": view(active),
            "versions": [view(table) for table in versions],
        }


def update(body, actor):
    try:
        tolerances = validate_tolerances({key: band.model_dump() for key, band in body.tolerances.items()})
    except ValueError as exc:
        raise HTTPException(422, str(exc)) from exc
    with Session.begin() as db:
        current(db, lock=True)  # seed on an empty install, then lock the pointer
        latest = db.scalar(select(func.max(ErrorTable.version))) or 0
        table = ErrorTable(
            version=latest + 1, label=body.label, tolerances=tolerances, author=actor,
        )
        db.add(table)
        db.flush()
        setting(db, lock=True).error_table_id = table.id
        record(db, actor, "error_table_updated", f"v{table.version}")
        return view(table)
