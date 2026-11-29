from collections import defaultdict

from src.business.error_tables import CHANNEL_LIMITS, tolerance_for
from src.business.features import FEATURES, matrix
from src.business.profile import PROFILE
from src.business.uncertainty import adjudicate

STATUS_LABELS = {
    "released": "可放行",
    "retest": "返检",
    "unproven": "待复测",
}


def enrich(base_rows, readings, calibration, error_table):
    """Attach score bounds and the release verdict of one error-table version.

    ``base_rows`` carry the point score and channel attribution already; only
    the uncertainty envelope depends on the error table, so signing can reuse
    the stored scores while re-adjudicating against a newer table.
    """
    tolerances = {key: tolerance_for(error_table["tolerances"], key) for key in FEATURES}
    release = PROFILE["release"]
    verdict = adjudicate(
        calibration, readings, tolerances, CHANNEL_LIMITS,
        scores=[row["score"] for row in base_rows],
        chunk_size=release["chunk_size"], budget_seconds=release["budget_seconds"],
    )
    rows = []
    for index, row in enumerate(base_rows):
        status = verdict["status"][index]
        rows.append({
            **row,
            "score_lower": round(float(verdict["lower"][index]), 6),
            "score_upper": round(float(verdict["upper"][index]), 6),
            "release_status": status,
            "release_label": STATUS_LABELS[status],
            "adjudication": verdict["reason"][index],
        })
    rows.sort(key=lambda item: (item["score_lower"], item["sample_id"]))
    return {
        "rows": rows,
        "error_table": {
            "version": int(error_table["version"]),
            "label": error_table["label"],
        },
        "batches": {
            "chunk_size": verdict["chunk_size"],
            "budget_seconds": verdict["budget_seconds"],
            "count": verdict["chunks"],
            "slowest_seconds": round(verdict["slowest_seconds"], 4),
            "timeouts": verdict["timeouts"],
        },
    }


def readjudicate(result, dataset_rows, error_table):
    """Re-adjudicate a stored run against another error-table version."""
    calibration = result.get("calibration")
    if calibration is None:
        raise ValueError("此计算单缺少模型快照，无法按误差表复核。")
    pending = {row["sample_id"]: row for row in dataset_rows if row["split"] == "pending"}
    missing = [row["sample_id"] for row in result["rows"] if row["sample_id"] not in pending]
    if missing:
        raise ValueError("数据集缺少待检读数，无法按误差表复核。")
    readings = matrix([{key: pending[row["sample_id"]][key] for key in FEATURES} for row in result["rows"]])
    return enrich(result["rows"], readings, calibration, error_table)


def bench_assignments(result):
    """Split samples into retest queues, pending retests and routine hand-off."""
    queues = defaultdict(list)
    routine = []
    awaiting = []
    for row in result["rows"]:
        status = row.get("release_status")
        if status == "retest":
            queues[row["decision"]].append({
                "sample_id": row["sample_id"], "batch": row["batch"], "margin": row["margin"],
            })
        elif status == "unproven":
            awaiting.append(row["sample_id"])
        else:
            routine.append(row["sample_id"])
    return {
        "retest_queues": dict(queues),
        "routine_samples": routine,
        "awaiting_retest": awaiting,
        "score_threshold": result["threshold"],
        "error_table": result.get("error_table"),
    }
