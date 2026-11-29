from fastapi import HTTPException
from fastapi.responses import FileResponse, Response

from src.business.profile import PROFILE
from src.config.settings import ARTIFACTS, Session
from src.services import reviews, runs
from src.utils.csv_data import render_csv

# Columns pinned onto the release sheet so the applied error table and score
# limits are always visible next to every released sample.
PINNED = ("error_table_version", "error_table_label", "score_threshold")


def result_keys():
    return [column["key"] for column in PROFILE["result_columns"]]


def download(run_id):
    with Session() as db:
        run = runs.require(db, run_id)
        if not run.artifact:
            raise HTTPException(409, "计算完成后才能导出。")
        path = ARTIFACTS / run.artifact
        if not path.is_file():
            raise HTTPException(409, "找不到导出产物，请创建新的计算单。")
        return FileResponse(path, media_type="text/csv; charset=utf-8", filename=f"{run_id}-analysis.csv")


def signed_download(run_id):
    with Session() as db:
        runs.require(db, run_id)
        sheet = reviews.handoff(db, run_id)
        if sheet is None:
            raise HTTPException(409, "复核员签发后才能下载交接单。")
        rows = [
            {**row, "error_table_version": sheet.error_table_version,
             "error_table_label": sheet.error_table_label, "score_threshold": sheet.threshold}
            for row in sheet.rows
        ]
        contents = render_csv(rows, result_keys() + ["reviewer", "review_note", *PINNED], protect=True)
        return Response(
            "﻿" + contents,
            media_type="text/csv",
            headers={"Content-Disposition": f'attachment; filename="{run_id}-handoff.csv"'},
        )
