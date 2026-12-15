"""Synthetic fixtures only. No recordings are required or distributed."""

import io
import struct
import unittest
from pathlib import Path
from unittest.mock import MagicMock

import lzf
import numpy as np

from adapters.pcd import xyz
from adapters.slam3d import load
from core.model import Frame, Recording
from plugins.loop_closure.parse import analyze


def parse(text, edges=None):
    log = MagicMock(name="log")
    log.name = "node.log"
    log.open.return_value = io.StringIO(text)
    frames = [
        Frame(k, k * 100, [0, 0, 0], [0, 0, 0, 1], yaw, False)
        for k, yaw in [(1, 179), (2, -179), (3, 0)]
    ]
    return analyze(
        Recording(Path("."), "sample", "", frames, edges or {}, log, None, {})
    )


class ParserTests(unittest.TestCase):
    def test_resolved_duplicates_never_overwrite_the_real_score(self):
        model, raw = (
            parse("""apply adaptive fov target shift, detected_target_kf=0, shifted_target_kf=1, source_kf=2, heading_diff_deg=165
apply adaptive fov target shift, detected_target_kf=4, shifted_target_kf=1, source_kf=2, heading_diff_deg=165, center_distance_after_m=0.33
loop_match pair=1->2 stage=ndt score=0.1 converged=1
candi pair=1->2 result=reject score=0.3/0.6 reason=normal_aware_score_below_threshold
candi pair=1->2 result=reject score=0/0.6 reason=resolved_pair_duplicate_before_match
loop_candidates kf=2 total=2 entered=1 accepted=0""")
        )
        (event,) = model["events"]
        self.assertEqual(event["shifts"], [0, 4])
        self.assertEqual(event["centerDistance"], 0.33)
        self.assertEqual(event["duplicates"], 1)
        self.assertEqual((event["score"], event["threshold"]), (0.3, 0.6))
        self.assertEqual((event["heading"], event["yaw"]), (165, 2))
        self.assertIn("0.3/0.6", raw[event["line"]])
        self.assertEqual(event["lines"], list(range(1, 7)))

    def test_suppression_and_later_promotion(self):
        model, _ = parse(
            """candi pair=1->3 result=accept score=0.7/0.6 reason=none
candi pair=2->3 result=accept score=0.9/0.6 reason=none
loop_candidates kf=3 total=2 entered=2 accepted=2
suppress overlapping loop candidate, source_kf=3, target_kf=1, kept_target_kf=2
append arbitrated loop edge, kf_pair=2 -> 3
loop edge suspended, kf_pair=2 -> 3
[LoopCoverageAudit] schedule mode=save_finalization
loop edge restored as pending review, kf_pair=2 -> 3
loop edge promoted to active, kf_pair=2 -> 3""",
            {(2, 3): 0},
        )
        a, b = model["events"]
        self.assertTrue(a["match"])
        self.assertEqual(a["status"], "suppressed")
        self.assertEqual(
            [s["status"] for s in b["history"]],
            ["pending", "suspended", "restored", "active"],
        )
        self.assertEqual(b["phase"], "online")
        self.assertTrue(b["history"][-1]["save"])
        self.assertEqual(b["level"], 0)

    def test_partial_summary_and_early_exit(self):
        model, _ = parse("""loop_match pair=1->3 stage=ndt score=1 converged=1
loop_match pair=2->3 stage=ndt score=0.8 converged=1
candi pair=1->3 result=reject score=0/0.6 reason=ndt_fitness_above_threshold
loop_candidates kf=3 total=2 entered=2 accepted=0""")
        a, b = model["events"]
        self.assertIsNone(a["score"])
        self.assertEqual(b["status"], "incomplete")
        self.assertEqual(b["stages"]["ndt"]["score"], 0.8)
        self.assertIsNone(b["threshold"])

    def test_audits_preserve_repeated_attempts(self):
        model, _ = (
            parse("""apply adaptive fov target shift, detected_target_kf=1, shifted_target_kf=2, source_kf=3, heading_diff_deg=55
loop_match pair=2->3 stage=ndt score=0.9 converged=1
[LoopCoverageAudit] rejected relation=1, older_kf=1, newer_kf=3, mode=online_incremental, fail_reason=ndt_fitness_above_threshold, match_score=0
[LoopCoverageAudit] schedule mode=save_finalization
loop_match pair=2->3 stage=ndt score=0.12 converged=1
append arbitrated loop edge, kf_pair=2 -> 3
loop edge promoted to active, kf_pair=2 -> 3
[LoopCoverageAudit] accepted relation=1, older_kf=1, newer_kf=3, matched_target_kf=2, mode=save_finalization, match_score=0.8""")
        )
        a, b = model["events"]
        self.assertEqual((a["old"], a["phase"], a["status"]), (2, "audit", "rejected"))
        self.assertEqual((b["phase"], b["score"], b["status"]), ("save", 0.8, "active"))
        self.assertEqual(b["lines"], [5, 6, 7, 8])
        self.assertIsNone(b["threshold"])

    def test_graph_alone_is_not_matching_evidence(self):
        model, _ = parse("", {(1, 2): 0})
        (e,) = model["events"]
        self.assertEqual(e["status"], "unknown")
        self.assertIsNone(e["match"])
        self.assertFalse(e["lines"])

    def test_trace_budget_does_not_report_placeholder_score(self):
        model, raw = parse("""lc0529 search source_kf=3 status=selected eligible=3 kept=2 ids=1,2, pool=0,1,2,
loop_match pair=1->3 stage=ndt score=0.127301 converged=1
loop_match pair=1->3 stage=normal_gated_surfel score=0.473487 converged=1 valid=0.546868 rmse=0.0903553
lc0529 budget source_kf=3 stop_at_index=1 pending=1 reason=batch_time_limit
lc0529 match source_kf=3 detected=1 target=1 index=0 entered=1 result=reject reason=normal_aware_score_below_threshold score=0.47349 threshold=0.55000
candi pair=1->3 result=reject score=0.473/0.550 reason=normal_aware_score_below_threshold
lc0529 match source_kf=3 detected=2 target=2 index=1 entered=0 result=unresolved reason=none
candi pair=2->3 result=reject score=0/0.55 reason=none
loop_candidates kf=3 total=2 entered=1 accepted=0
lc0529 search source_kf=4 status=skipped reason=success_cooldown last=3""")
        a, b = model["events"]
        self.assertEqual((a["status"], a["score"]), ("rejected", 0.47349))
        self.assertEqual(a["stages"]["normal_gated_surfel"]["metrics"]["valid"], 0.546868)
        self.assertEqual((b["status"], b["score"], b["match"]), ("unattempted", None, None))
        self.assertEqual(b["reason"], "batch_time_limit")
        self.assertIn(4, b["lines"])
        self.assertEqual(model["searches"][3]["pool"], [0, 1, 2])
        self.assertEqual(model["searches"][4]["reason"], "success_cooldown")
        self.assertIn("status=skipped", raw[model["searches"][4]["line"]])

    def test_no_map(self):
        with self.assertRaises(ValueError):
            load(str(Path(__file__).parent))


class PointCloudTests(unittest.TestCase):
    def read(self, data, mode, n):
        header = f"FIELDS z x y intensity\nSIZE 4 4 4 4\nTYPE F F F F\nPOINTS {n}\nDATA {mode}\n"
        path = MagicMock()
        path.open.return_value = io.BytesIO(header.encode() + data)
        path.stat.return_value.st_size = len(data)
        return xyz(path)

    def test_interleaved_nonfinite(self):
        buf = np.array([[3, 1, 2, 4], [0, 1, np.nan, 0]], dtype="<f4").tobytes()
        np.testing.assert_equal(self.read(buf, "binary", 2), [[1, 2, 3]])

    def test_compressed_planar(self):
        plane = np.repeat(np.array([3, 1, 2, 4], dtype="<f4"), 32).tobytes()
        buf = lzf.compress(plane)
        result = self.read(
            struct.pack("<II", len(buf), len(plane)) + buf, "binary_compressed", 32
        )
        np.testing.assert_equal(result, np.tile([1, 2, 3], (32, 1)))

    def test_truncated(self):
        with self.assertRaises(ValueError):
            self.read(b"bad", "binary", 1)
