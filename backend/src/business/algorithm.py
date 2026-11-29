import numpy as np

from src.business.boundary import calibrate
from src.business.features import FEATURES, groups, matrix
from src.business.handoff import enrich
from src.business.recommendations import disposition
from src.business.uncertainty import snapshot


def point_predictions(rows, parameter):
    """Fit on reference, score pending, and return the model snapshot.

    Nothing here depends on the bench error table; the table only widens the
    per-reading box used later to bound the score.
    """
    reference, validation, pending = groups(rows)
    scaler, model, threshold, validation_scores = calibrate(
        matrix(reference), matrix(validation), parameter,
    )
    readings = matrix(pending)
    standardized = scaler.transform(readings)
    scores = model.decision_function(standardized)
    report = []
    for row, score, z in zip(pending, scores, standardized, strict=True):
        report.append({
            "sample_id": row["sample_id"],
            "batch": row["batch"],
            "score": round(float(score), 6),
            "margin": round(float(score - threshold), 6),
            **disposition(score, threshold, z),
        })
    report.sort(key=lambda row: (row["margin"], row["sample_id"]))
    return {
        "rows": report,
        "threshold": round(threshold, 6),
        "calibration": snapshot(scaler, model, threshold),
        "metrics": [
            {"label": "正常参考件", "value": len(reference)},
            {"label": "独立正常留出件", "value": len(validation)},
            {"label": "留出告警比例", "value": round(float(np.mean(validation_scores < threshold)), 4)},
            {"label": "支持向量", "value": int(model.support_.size)},
            {"label": "阈值", "value": round(threshold, 6)},
        ],
    }


def analyze(rows, parameter, error_table):
    """Full analysis: point scores plus the release verdict for one error table."""
    result = point_predictions(rows, parameter)
    _, _, pending = groups(rows)
    readings = matrix([{key: row[key] for key in FEATURES} for row in pending])
    ordered = {row["sample_id"]: row for row in result["rows"]}
    base = [ordered[row["sample_id"]] for row in pending]
    enriched = enrich(base, readings, result["calibration"], error_table)
    return {
        **result,
        "rows": enriched["rows"],
        "error_table": enriched["error_table"],
        "batches": enriched["batches"],
    }
