from fastapi import APIRouter, Depends, HTTPException

from src.business.handoff import bench_assignments, readjudicate
from src.config.settings import Session
from src.constants.workflow import Stage
from src.models.dataset import Dataset
from src.schemas.requests import ErrorTableUpdate
from src.schemas.resources import handoff_view
from src.services import error_tables, reviews
from src.services.runs import require
from src.routes.dependencies import analyst

router = APIRouter(tags=["对讲接头业务"])


@router.get("/domain/bench-routing/{run_id}")
def route_retests(run_id: str):
    with Session() as db:
        run = require(db, run_id)
        if run.status != Stage.SUCCEEDED.value:
            raise HTTPException(409, "计算完成后才能分配返检台架。")
        return {"run_id": run.id, **bench_assignments(run.result)}


@router.post("/domain/bench-routing/{run_id}/recheck")
def recheck_against_current_table(run_id: str):
    """Preview release verdicts under the error table in force right now."""
    with Session() as db:
        run = require(db, run_id)
        if run.status != Stage.SUCCEEDED.value:
            raise HTTPException(409, "计算完成后才能按误差表复核。")
        table = error_tables.current(db)
        dataset = db.get(Dataset, run.dataset_id)
        try:
            adjudicated = readjudicate(run.result, dataset.rows, {
                "version": table.version, "label": table.label, "tolerances": table.tolerances,
            })
        except ValueError as exc:
            raise HTTPException(409, str(exc)) from exc
        return {"run_id": run.id, **adjudicated, "threshold": run.result["threshold"]}


@router.get("/error-tables")
def list_error_tables():
    return error_tables.list_tables()


@router.post("/error-tables", status_code=201)
def update_error_table(body: ErrorTableUpdate, account=Depends(analyst)):
    return error_tables.update(body, account.email)


@router.get("/runs/{run_id}/handoff")
def read_handoff(run_id: str):
    with Session() as db:
        sheet = reviews.handoff(db, run_id)
        if sheet is None:
            raise HTTPException(404, "此计算单尚未签发放行。")
        return handoff_view(sheet)
