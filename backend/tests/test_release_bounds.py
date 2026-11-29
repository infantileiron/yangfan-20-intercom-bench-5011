"""Offline checks for score bounds and the release gate.

Run from ``backend`` with ``python -m unittest tests.test_release_bounds``.
No database or Redis is needed; these exercise the business layer directly.
"""
import unittest

import numpy as np

from src.business.boundary import calibrate
from src.business.demo import demo_rows
from src.business.error_tables import CHANNEL_LIMITS, DEFAULT_TOLERANCES, tolerance_for
from src.business.features import FEATURES, groups, matrix
from src.business.uncertainty import (
    adjudicate,
    point_scores,
    reading_boxes,
    release_status,
    score_range,
    snapshot,
)


def fitted():
    rows = demo_rows()
    reference, validation, pending = groups(rows)
    scaler, model, threshold, _ = calibrate(matrix(reference), matrix(validation), 10)
    return rows, reference, validation, pending, snapshot(scaler, model, threshold)


def tolerances(width):
    return {key: (width, width) for key in FEATURES}


class BoundsTest(unittest.TestCase):
    def test_bounds_contain_measured_score(self):
        _, _, _, pending, calibration = fitted()
        readings = matrix([{key: row[key] for key in FEATURES} for row in pending])
        low, high = reading_boxes(readings, tolerances(2.0), CHANNEL_LIMITS)
        lower, upper = score_range(calibration, low, high)
        scores = point_scores(calibration, readings)
        self.assertTrue(np.all(lower <= scores + 1e-9))
        self.assertTrue(np.all(scores <= upper + 1e-9))

    def test_monte_carlo_inside_box(self):
        _, _, _, _, calibration = fitted()
        rng = np.random.default_rng(11)
        keys = list(FEATURES)
        floor = [CHANNEL_LIMITS[key][0] for key in keys]
        ceiling = [CHANNEL_LIMITS[key][1] for key in keys]
        points = rng.uniform(floor, ceiling, size=(40, len(keys)))
        for test_tolerances in (tolerances(0.1), tolerances(1.0), tolerances(5.0)):
            low, high = reading_boxes(points, test_tolerances, CHANNEL_LIMITS)
            lower, upper = score_range(calibration, low, high)
            for index in range(points.shape[0]):
                inside = rng.uniform(low[index], high[index], size=(200, len(keys)))
                sampled = point_scores(calibration, inside)
                self.assertGreaterEqual(sampled.min(), lower[index] - 1e-9)
                self.assertLessEqual(sampled.max(), upper[index] + 1e-9)
                self.assertLessEqual(lower[index], upper[index] + 1e-12)

    def test_release_rule(self):
        self.assertEqual(release_status(0.5, 1.0, 0.0), "released")
        self.assertEqual(release_status(-2.0, -1.0, 0.0), "retest")
        self.assertEqual(release_status(-1.0, 1.0, 0.0), "unproven")

    def test_demo_samples_classified(self):
        _, _, _, pending, calibration = fitted()
        readings = matrix([{key: row[key] for key in FEATURES} for row in pending])
        smoothed = {key: tolerance_for(DEFAULT_TOLERANCES, key) for key in FEATURES}
        verdict = adjudicate(calibration, readings, smoothed, CHANNEL_LIMITS)
        result = {row["sample_id"]: status for row, status in zip(pending, verdict["status"])}
        self.assertEqual(result["IC-P01"], "retest")
        self.assertEqual(result["IC-P02"], "released")
        self.assertEqual(result["IC-P08"], "unproven")

    def test_batches_are_deterministic(self):
        _, _, _, pending, calibration = fitted()
        readings = matrix([{key: row[key] for key in FEATURES} for row in pending])
        whole = adjudicate(calibration, readings, tolerances(0.2), CHANNEL_LIMITS, chunk_size=1000)
        split = adjudicate(calibration, readings, tolerances(0.2), CHANNEL_LIMITS, chunk_size=3)
        self.assertEqual(whole["chunks"], 1)
        self.assertGreater(split["chunks"], 1)
        self.assertEqual(list(whole["status"]), list(split["status"]))

    def test_over_budget_batch_is_unproven(self):
        _, _, _, pending, calibration = fitted()
        readings = matrix([{key: row[key] for key in FEATURES} for row in pending])
        verdict = adjudicate(
            calibration, readings, tolerances(0.2), CHANNEL_LIMITS, budget_seconds=-1.0,
        )
        self.assertEqual(set(verdict["status"]), {"unproven"})
        self.assertEqual(verdict["timeouts"], verdict["chunks"])
        self.assertTrue(np.all(np.isfinite(verdict["lower"])))
        self.assertTrue(np.all(np.isfinite(verdict["upper"])))


if __name__ == "__main__":
    unittest.main()
