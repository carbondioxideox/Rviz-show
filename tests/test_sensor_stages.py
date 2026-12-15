"""Regressions for the boundaries exercised with real B2 and 0529 inputs."""
from pathlib import Path
from tempfile import TemporaryDirectory
import json
import struct
import unittest

from adapters.bag import Cdr, IMU, Segment, Topic, read_cloud, read_imu
from adapters.stages import read_stages
from adapters.portable import load


class Writer:
    def __init__(self, endian):
        self.data = bytearray()
        self.endian = endian

    def write(self, kind, value):
        packed = struct.pack(self.endian + kind, value)
        self.data.extend(bytes(-len(self.data) % min(len(packed), 8)))
        self.data.extend(packed)

    def string(self, value):
        text = value.encode() + b"\0"
        self.write("I", len(text))
        self.data.extend(text)

    def finish(self):
        return (b"\0\1\0\0" if self.endian == "<" else b"\0\0\0\0") + self.data


class SensorTests(unittest.TestCase):
    def test_cdr_big_endian_and_truncated(self):
        w = Writer(">")
        w.write("B", 4)
        w.write("I", 25)
        r = Cdr(w.finish())
        self.assertEqual((r.read("B"), r.read("I")), (4, 25))
        with self.assertRaisesRegex(ValueError, "截断"):
            r.read("I")

    def test_organized_cloud_respects_padding_and_filters_nan(self):
        w = Writer("<")
        w.write("i", 11)
        w.write("I", 50)
        w.string("lidar")
        for value in (2, 1, 3):
            w.write("I", value)
        for i, name in enumerate(("x", "y", "z")):
            w.string(name)
            w.write("I", i*4)
            w.write("B", 7)
            w.write("I", 1)
        w.write("B", 0)
        for value in (12, 16, 32):
            w.write("I", value)
        w.data.extend(struct.pack("<fffIfffI", 1, 2, 3, 0, float("nan"), 4, 5, 0))
        w.write("B", 0)
        points, meta = read_cloud(w.finish())
        self.assertEqual(points.tolist(), [[1, 2, 3]])
        self.assertEqual((meta["total"], meta["valid"], meta["preview"]), (2, 1, 1))
        self.assertEqual((meta["frame"], meta["rowStep"]), ("lidar", 16))

    def test_cloud_detail_columns_follow_valid_xyz(self):
        w = Writer("<")
        w.write("i", 11)
        w.write("I", 50)
        w.string("lidar")
        fields = [("x", 0, 7), ("y", 4, 7), ("z", 8, 7), ("intensity", 12, 7), ("sensor_id", 16, 2)]
        for value in (1, 3, len(fields)):
            w.write("I", value)
        for name, offset, code in fields:
            w.string(name)
            w.write("I", offset)
            w.write("B", code)
            w.write("I", 1)
        w.write("B", 0)
        for value in (17, 51, 51):
            w.write("I", value)
        for row in ((1, 2, 3, 15.5, 0), (float("nan"), 4, 5, 29, 0), (6, 7, 8, 41, 1)):
            w.data.extend(struct.pack("<ffffB", *row))
        w.write("B", 0)
        raw = w.finish()
        points, meta = read_cloud(raw, point_details=True)
        self.assertEqual(meta["pointDetails"], ["intensity", "sensor_id"])
        self.assertEqual(points.tolist(), [[1, 2, 3, 15.5, 0], [6, 7, 8, 41, 1]])
        self.assertEqual(read_cloud(raw)[0].tolist(), [[1, 2, 3], [6, 7, 8]])

    def test_step_across_segments_and_equal_timestamps(self):
        topic = Topic("/cloud", "", "cdr")
        for times in ((10, 20, 50), (20, 30, 40)):
            segment = Segment(Path("data.db3"))
            segment.times.extend(times)
            topic.segments.append(segment)
        self.assertEqual(topic.adjacent_times(20), (10, 30))
        self.assertEqual(topic.adjacent_times(10), (None, 20))
        self.assertEqual(topic.adjacent_times(50), (40, None))

    def test_imu_preserves_samples_and_covariance(self):
        w = Writer("<")
        w.write("i", 1)
        w.write("I", 0)
        w.string("imu")
        for value in range(37):
            w.write("d", value)
        msg = read_imu(w.finish())
        self.assertEqual(msg["gyro"], [13, 14, 15], IMU)
        self.assertEqual(msg["accel"], [25, 26, 27])
        self.assertEqual(msg["accelCov"], list(range(28, 37)))


class PortableStages(unittest.TestCase):
    def test_stage_inputs_are_scoped_and_named(self):
        with TemporaryDirectory(prefix="slam-stage-fixture-") as temp:
            root = Path(temp)
            traj = root / "trajectory.tum"
            traj.write_text("1 0 0 0 0 0 0 1\n")
            bundle = root / "stage_clouds"
            bundle.mkdir()
            f = bundle / "input.pcd"
            f.write_text("placeholder for path validation")
            (root / "run.json").write_text(json.dumps({"algorithm": "Alternate Mapper"}))
            stream = root / "stages.jsonl"
            row = {"stage": "deskew", "frame": 0, "status": "observed",
                   "input_cloud": "input.pcd", "output_cloud": "absent.pcd", "coordinate_frame": "lidar"}
            stream.write_text(json.dumps(row) + "\n")
            info, stages, clouds, _ = read_stages(load(root, traj))
            self.assertEqual(info["algorithm"], "Alternate Mapper")
            self.assertTrue(stages[0]["inputCloud"])
            self.assertTrue(stages[0]["artifact_missing"])
            self.assertEqual(clouds[(0, "input")], f)
            row["input_cloud"] = "../other.pcd"
            stream.write_text(json.dumps(row) + "\n")
            with self.assertRaisesRegex(ValueError, "stage_clouds"):
                read_stages(load(root, traj))
