from fastapi import HTTPException
from sqlalchemy import select
from sqlalchemy.exc import IntegrityError

from src.business.handoff import readjudicate
from src.config.settings import Session
from src.constants.workflow import Decision, Stage
from src.models.dataset import Dataset
from src.models.handoff import Handoff
from src.models.review import Review
from src.schemas.resources import handoff_view, review_view
from src.services import error_tables, runs
from src.services.audit import record


def lookup(db, run_id):
    return db.scalar(select(Review).where(Review.run_id == run_id))


def handoff(db, run_id):
    return db.scalar(select(Handoff).where(Handoff.run_id == run_id))


def list_reviews():
    with Session() as db:
        return [review_view(review) for review in db.scalars(select(Review).order_by(Review.created_at.desc()))]


def sign(run_id, body, reviewer):
    with Session.begin() as db:
        run = runs.require(db, run_id)
        if run.status != Stage.SUCCEEDED.value:
            raise HTTPException(409, "计算成功后才能签审。")
        if lookup(db, run_id) is not None:
            raise HTTPException(409, "此计算单已有交接决定。")
        if body.decision == Decision.APPROVE:
            return approve(db, run, body, reviewer)
        return hold(db, run, body, reviewer)


def hold(db, run, body, reviewer):
    samples = list(dict.fromkeys(body.samples))
    if set(samples) - {row["sample_id"] for row in run.result["rows"]}:
        raise HTTPException(422, "签审样本不属于这次计算。")
    review = Review(run_id=run.id, decision=Decision.HOLD.value, samples=samples, note=body.note, reviewer=reviewer)
    db.add(review)
    record(db, reviewer, "review_hold", run.id)
    _flush_unique(db)
    return review_view(review)


def approve(db, run, body, reviewer):
    # Locking the pointer makes the table that sign-off pins atomic against a
    # concurrent error-table update: whichever commits first wins, and the sheet
    # records exactly that version.
    table = error_tables.current(db, lock=True)
    if handoff(db, run.id) is not None:
        raise HTTPException(409, "此计算单已有交接单。")
    return _approve_with_dataset(db, run, body, reviewer, table)


def _approve_with_dataset(db, run, body, reviewer, table):
    dataset = db.get(Dataset, run.dataset_id)
    try:
        adjudicated = readjudicate(run.result, dataset.rows, {
            "version": table.version, "label": table.label, "tolerances": table.tolerances,
        })
    except ValueError as exc:
        raise HTTPException(409, str(exc)) from exc
    by_sample = {row["sample_id"]: row for row in adjudicated["rows"]}
    valid = set(by_sample)
    samples = list(dict.fromkeys(body.samples))
    if set(samples) - valid:
        raise HTTPException(422, "签审样本不属于这次计算。")
    if not samples:
        raise HTTPException(422, "签发至少需要勾选一条结果。")
    blocked = [sample for sample in samples if by_sample[sample]["release_status"] != "released"]
    if blocked:
        raise HTTPException(
            409,
            "以下接头的分数在误差范围内未全部不低于返检线，不能签发放行，请标待复测："
            + "、".join(blocked),
        )
    rows = [
        {**by_sample[sample], "reviewer": reviewer, "review_note": body.note}
        for sample in samples
    ]
    review = Review(
        run_id=run.id, decision=Decision.APPROVE.value, samples=samples, note=body.note, reviewer=reviewer,
    )
    db.add(review)
    sheet = Handoff(
        run_id=run.id, error_table_id=table.id, error_table_version=table.version,
        error_table_label=table.label, threshold=run.result["threshold"], rows=rows,
        reviewer=reviewer, note=body.note,
    )
    db.add(sheet)
    record(db, reviewer, "review_approve", run.id)
    _flush_unique(db)
    return {**review_view(review), "handoff": handoff_view(sheet)}


def _flush_unique(db):
    try:
        db.flush()
    except IntegrityError as exc:
        raise HTTPException(409, "此计算单已有交接决定。") from exc
