import io
import unittest
from pathlib import Path
from unittest.mock import MagicMock

from adapters import portable
from plugins.loop_closure.summary import Overview

POSES = """# t tx ty tz qx qy qz qw
1.000 2 0 0 0 0 0 1
1.201 3 0 0 0 0 1 0
"""


def trajectory(text=POSES):
    path = MagicMock(spec=Path)
    path.name = "trajectory.tum"
    path.stem = "trajectory"
    path.open.return_value = io.StringIO(text)
    path.stat.return_value.st_size = len(text)
    path.is_dir.return_value = False
    return portable.load(path, path)


def parsed(text):
    rec = trajectory()
    rec.log = MagicMock(spec=Path)
    rec.log.name = "loops.jsonl"
    rec.log.stat.return_value.st_size = len(text)
    rec.log.open.return_value = io.StringIO(text)
    return portable.analyze(rec)


class PortableTests(unittest.TestCase):
    def test_trajectory_without_log(self):
        rec = trajectory()
        self.assertEqual([f.time for f in rec.frames], [1000, 1201])
        self.assertAlmostEqual(rec.frames[-1].yaw, 180)
        self.assertIsNone(rec.global_map)
        self.assertEqual(portable.analyze(rec)[0]["events"], [])

    def test_invalid_pose_and_time(self):
        for bad in [
            "1.201 0 0 0 0 0 0 1",
            "1.4 nan 0 0 0 0 0 1",
            "2 0 0 0 0 0 0 0",
            "1700000000000 0 0 0 0 0 0 1",
            "2 3 4",
        ]:
            with self.subTest(bad=bad), self.assertRaisesRegex(ValueError, "第 4 行"):
                trajectory(POSES + bad)

    def test_separate_attempts_and_line_numbers(self):
        model, raw = parsed(
            '\n{"old":0,"new":1,"status":"rejected","ndt_fitness":1.2}\n'
            '{"old":0,"new":1,"status":"active","phase":"save","fov_deg":0,"center_distance_m":1.1}'
        )
        a, b = model["events"]
        self.assertEqual(a["lines"], [2])
        self.assertIsNone(a["stages"]["ndt"]["converged"])
        self.assertEqual(a["yaw"], 180)
        self.assertIsNone(a["score"])
        self.assertEqual(b["heading"], 0)
        self.assertEqual(b["centerDistance"], 1.1)
        self.assertIn('"active"', raw[b["line"]])

    def test_bad_reference_or_unbounded_scores(self):
        for text in [
            '{"old":1,"new":0,"status":"passed"}',
            '{"old":0,"new":2,"status":"active"}',
            '{"old":0,"new":1,"status":"passed","score":2}',
            '{"old":0,"new":1,"status":"maybe"}',
        ]:
            with self.subTest(text=text), self.assertRaisesRegex(ValueError, "第 1 行"):
                parsed(text)


class OverviewTests(unittest.TestCase):
    def test_snapshot_and_counts(self):
        stats = Overview()
        for n, line in enumerate(
            [
                "loop_candidates kf=7 result_counts=ndt_fitness_above_threshold:2;resolved_pair_duplicate_before_match:1",
                "optimize finished, loops: 1, accepted: 1, active: 0",
                "mode=save_finalization",
                "optimize finished, loops: 2, accepted: 2, active: 1",
            ],
            1,
        ):
            stats.observe(n, line)
        result = stats.summarize({7: {"total": 3, "entered": 2, "accepted": 0}})
        self.assertEqual(result["online"]["active"], 0)
        self.assertEqual(result["save"]["active"], 1)
        self.assertEqual(result["counts"], {"ndt_fitness_above_threshold": 2})
        self.assertEqual(result["verified"], 1)

    def test_inconsistent_batch_not_accepted(self):
        stats = Overview()
        stats.observe(1, "loop_candidates kf=5 result_counts=surfel_not_converged:2")
        result = stats.summarize({5: {"total": 1, "entered": 1, "accepted": 0}})
        self.assertEqual(result["verified"], 0)
        self.assertIsNone(result["online"])
        self.assertIsNone(result["save"])
