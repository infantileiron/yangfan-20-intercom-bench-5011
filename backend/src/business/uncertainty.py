"""Score bounds under per-channel bench tolerances.

The one-class SVM decision function is

    f(z) = b + sum_i alpha_i * exp(-gamma * ||z - sv_i||^2)

A bench reading is only known to lie inside a per-channel box ``[low, high]``
given by the error table.  For a single support vector the squared distance to
that box is bounded by the distance to the nearest and to the farthest point of
the box; both are computed axis by axis.  Because every kernel term is bounded
independently, substituting the bound that gives the smallest possible weighted
sum yields a sound lower bound of ``f`` over the whole box, and the largest
possible sum a sound upper bound.  The extrema for different support vectors may
not share one corner, so the bounds are conservative, never optimistic — which
is exactly what a release gate needs.
"""

import time

import numpy as np

from src.business.features import FEATURES

CHUNK_SIZE = 256
CHUNK_BUDGET_SECONDS = 10.0


def normalize_tolerances(tolerances):
    """Return ``{channel: (low, high)}`` absolute half-widths for each channel."""
    normalized = {}
    for key in FEATURES:
        item = (tolerances or {}).get(key) or {}
        low = float(item.get("low", 0.0))
        high = float(item.get("high", 0.0))
        if low < 0 or high < 0:
            raise ValueError("误差表容差不能为负数。")
        normalized[key] = (low, high)
    return normalized


def reading_boxes(readings, tolerances, limits):
    """Per-channel reading boxes, clipped to the documented channel range."""
    keys = tuple(FEATURES)
    low = np.asarray([tolerances[key][0] for key in keys], dtype=float)
    high = np.asarray([tolerances[key][1] for key in keys], dtype=float)
    floor = np.asarray([limits[key][0] for key in keys], dtype=float)
    ceiling = np.asarray([limits[key][1] for key in keys], dtype=float)
    boxes_low = np.maximum(np.asarray(readings, dtype=float) - low, floor)
    boxes_high = np.minimum(np.asarray(readings, dtype=float) + high, ceiling)
    return boxes_low, boxes_high


def snapshot(scaler, model, threshold):
    """Persistable copy of the fitted model, enough to rescore later sign-offs."""
    return {
        "center": [float(value) for value in scaler.center_],
        "scale": [float(value) for value in scaler.scale_],
        "support_vectors": np.asarray(model.support_vectors_, dtype=float).tolist(),
        "dual_coef": np.asarray(model.dual_coef_, dtype=float).ravel().tolist(),
        "intercept": float(model.intercept_[0]),
        "gamma": float(model._gamma),
        "threshold": float(threshold),
    }


def _arrays(calibration):
    center = np.asarray(calibration["center"], dtype=float)
    scale = np.asarray(calibration["scale"], dtype=float)
    support = np.asarray(calibration["support_vectors"], dtype=float)
    weights = np.asarray(calibration["dual_coef"], dtype=float).ravel()
    return center, scale, support, weights


def point_scores(calibration, readings, block=512):
    """Decision-function values, identical to ``model.decision_function``."""
    center, scale, support, weights = _arrays(calibration)
    gamma = float(calibration["gamma"])
    offset = float(calibration["intercept"])
    unit = (np.asarray(readings, dtype=float) - center) / scale
    scores = np.empty(unit.shape[0], dtype=float)
    for start in range(0, unit.shape[0], block):
        stop = min(start + block, unit.shape[0])
        squared = ((unit[start:stop, None, :] - support[None, :, :]) ** 2).sum(axis=2)
        scores[start:stop] = offset + np.exp(-gamma * squared) @ weights
    return scores


def score_range(calibration, boxes_low, boxes_high):
    """Sound lower/upper bounds of the score over each reading box."""
    center, scale, support, weights = _arrays(calibration)
    gamma = float(calibration["gamma"])
    offset = float(calibration["intercept"])
    low_unit = (np.asarray(boxes_low, dtype=float) - center) / scale
    high_unit = (np.asarray(boxes_high, dtype=float) - center) / scale

    count = low_unit.shape[0]
    nearest = np.zeros((count, support.shape[0]), dtype=float)
    farthest = np.zeros((count, support.shape[0]), dtype=float)
    for axis in range(support.shape[1]):
        value = support[:, axis][None, :]
        below = low_unit[:, axis][:, None] - value
        above = high_unit[:, axis][:, None] - value
        inside = (low_unit[:, axis][:, None] <= value) & (value <= high_unit[:, axis][:, None])
        nearest += np.where(inside, 0.0, np.minimum(below * below, above * above))
        farthest += np.maximum(below * below, above * above)

    nearest = np.exp(-gamma * nearest)  # largest kernel value for each support vector
    farthest = np.exp(-gamma * farthest)  # smallest kernel value for each support vector
    positive = weights >= 0
    negative = ~positive
    # To bound the score from below, pair positive weights with the smallest
    # kernel term and negative weights with the largest; vice versa for above.
    lower = offset + (farthest[:, positive] * weights[positive]).sum(axis=1)
    lower += (nearest[:, negative] * weights[negative]).sum(axis=1)
    upper = offset + (nearest[:, positive] * weights[positive]).sum(axis=1)
    upper += (farthest[:, negative] * weights[negative]).sum(axis=1)
    return lower, upper


def release_status(lower, upper, threshold):
    """``released`` only when the whole box stays on the safe side of the line."""
    if lower >= threshold:
        return "released"
    if upper < threshold:
        return "retest"
    return "unproven"


def adjudicate(calibration, readings, tolerances, limits, scores=None,
               chunk_size=CHUNK_SIZE, budget_seconds=CHUNK_BUDGET_SECONDS):
    """Adjudicate in bounded chunks; over-budget chunks stay unproven.

    Every chunk is its own batch with its own wall-clock budget.  Samples in a
    chunk that cannot be adjudicated within the budget (or that raises) are
    marked ``unproven`` — pending retest — instead of being released or flagged
    on a guess.  Other chunks keep their released/retest verdicts.
    """
    threshold = float(calibration["threshold"])
    size = max(int(chunk_size), 1)
    readings = np.asarray(readings, dtype=float)
    total = readings.shape[0]
    if scores is None:
        scores = point_scores(calibration, readings)
    scores = np.asarray(scores, dtype=float)
    lower = np.full(total, np.nan)
    upper = np.full(total, np.nan)
    status = np.array(["unproven"] * total, dtype=object)
    reason = np.array(["not_evaluated"] * total, dtype=object)
    chunks = 0
    slowest = 0.0
    timeouts = 0

    for start in range(0, total, size):
        stop = min(start + size, total)
        chunks += 1
        began = time.perf_counter()
        try:
            boxes_low, boxes_high = reading_boxes(readings[start:stop], tolerances, limits)
            chunk_lower, chunk_upper = score_range(calibration, boxes_low, boxes_high)
            # Numerical guard: the measured score always lies inside the box.
            chunk_lower = np.minimum(chunk_lower, scores[start:stop])
            chunk_upper = np.maximum(chunk_upper, scores[start:stop])
        except Exception:
            elapsed = time.perf_counter() - began
            slowest = max(slowest, elapsed)
            timeouts += 1
            # Cannot bound this batch: leave the point score as a placeholder
            # envelope and force the samples to pending retest below.
            lower[start:stop] = scores[start:stop]
            upper[start:stop] = scores[start:stop]
            reason[start:stop] = "chunk_error"
            continue
        elapsed = time.perf_counter() - began
        slowest = max(slowest, elapsed)
        lower[start:stop] = chunk_lower
        upper[start:stop] = chunk_upper
        if elapsed > budget_seconds:
            timeouts += 1
            reason[start:stop] = "chunk_timeout"
            continue
        for index in range(start, stop):
            status[index] = release_status(lower[index], upper[index], threshold)
            reason[index] = "scored"

    return {
        "lower": lower,
        "upper": upper,
        "status": status,
        "reason": reason,
        "chunks": chunks,
        "slowest_seconds": slowest,
        "timeouts": timeouts,
        "chunk_size": size,
        "budget_seconds": float(budget_seconds),
    }
