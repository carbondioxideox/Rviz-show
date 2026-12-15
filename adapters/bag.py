"""Inspect recorded SQLite ROS 2 topics. No ROS installation or player is required."""
from array import array
from bisect import bisect_left, bisect_right
from collections import defaultdict
from contextlib import closing
from dataclasses import dataclass, field
from pathlib import Path
import sqlite3
import struct
import time

import numpy as np

PCD = "sensor_msgs/msg/PointCloud2"
IMU = "sensor_msgs/msg/Imu"
TF = "tf2_msgs/msg/TFMessage"
SCALARS = {1: "i1", 2: "u1", 3: "i2", 4: "u2", 5: "i4", 6: "u4", 7: "f4", 8: "f8"}
MAX_MESSAGE = 64 * 1024**2
MAX_MESSAGES = 4_000_000
PREVIEW_POINTS = 90_000


class Cdr:
    """CDR1 decoder for the three fixed ROS message schemas used below."""

    def __init__(self, raw):
        if len(raw) < 4 or raw[:2] not in (b"\0\0", b"\0\1"):
            raise ValueError("需要 CDR1 小端或大端消息")
        self.buf = memoryview(raw)[4:]
        self.endian = "<" if raw[1] else ">"
        self.pos = 0

    def read(self, kind):
        size = struct.calcsize(self.endian + kind)
        self.pos += -self.pos % min(size, 8)
        value = struct.unpack(self.endian + kind, self.bytes(size))[0]
        return value

    def bytes(self, size):
        if size > len(self.buf) - self.pos:
            raise ValueError("CDR 消息截断")
        data = self.buf[self.pos : self.pos + size]
        self.pos += size
        return data

    def string(self):
        size = self.read("I")
        data = self.bytes(size)
        if not data or data[-1] != 0 or size > 16_384:
            raise ValueError("CDR 字符串无效")
        return data[:-1].tobytes().decode("utf-8")

    def header(self):
        sec, ns = self.read("i"), self.read("I")
        if ns >= 1_000_000_000:
            raise ValueError("消息头纳秒数无效")
        return sec * 1000 + ns / 1e6, self.string()

    def vector(self, size):
        return [self.read("d") for _ in range(size)]


def read_cloud(raw, point_details=False):
    reader = Cdr(raw)
    stamp, frame = reader.header()
    height, width = reader.read("I"), reader.read("I")
    field_count = reader.read("I")
    if not 0 < field_count <= 128 or not height or not width:
        raise ValueError("PointCloud2 尺寸或字段数无效")
    fields = []
    for _ in range(field_count):
        name = reader.string()
        offset, code, count = reader.read("I"), reader.read("B"), reader.read("I")
        fields.append(dict(name=name, offset=offset, datatype=code, count=count))
    endian = ">" if reader.read("B") else "<"
    point_step, row_step = reader.read("I"), reader.read("I")
    buffer = reader.bytes(reader.read("I"))
    dense = bool(reader.read("B"))
    total = width * height
    if not point_step or row_step < width * point_step or height * row_step != len(buffer) or total > 2_000_000:
        raise ValueError("PointCloud2 数据长度、步长或点数无效")

    def values(f):
        kind = SCALARS.get(f["datatype"])
        if not kind or f["count"] != 1:
            return None
        dtype = np.dtype(endian + kind)
        if f["offset"] + dtype.itemsize > point_step:
            raise ValueError(f"PointCloud2 字段 {f['name']} 超出 point_step")
        return np.ndarray((height, width), dtype=dtype, buffer=buffer,
                          offset=f["offset"], strides=(row_step, point_step)).ravel()

    axes = {f["name"]: values(f) for f in fields if f["name"] in {"x", "y", "z"}}
    if set(axes) != {"x", "y", "z"} or any(v is None or v.dtype.kind != "f" for v in axes.values()):
        raise ValueError("缺少标量浮点 XYZ")
    with np.errstate(over="ignore", invalid="ignore"):
        xyz = np.column_stack([axes[k] for k in "xyz"]).astype("<f4", copy=False)
    valid_mask = np.isfinite(xyz).all(axis=1)
    valid = xyz[valid_mask]
    stride = max(1, (len(valid) + PREVIEW_POINTS - 1) // PREVIEW_POINTS)
    points = valid[::stride]
    names, columns = [], []
    for f in fields:
        data = values(f)
        if data is not None:
            if point_details and f["name"] in {"intensity", "sensor_id", "ring", "line"} and f["name"] not in names:
                names.append(f["name"])
                columns.append(data[valid_mask][::stride])
            finite = data[np.isfinite(data)]
            f["min"], f["max"] = ([float(np.min(finite)), float(np.max(finite))] if len(finite) else [None, None])
    bounds = [valid.min(axis=0).tolist(), valid.max(axis=0).tolist()] if len(valid) else None
    if columns:
        with np.errstate(over="ignore", invalid="ignore"):
            points = np.column_stack([points, *columns]).astype("<f4", copy=False)
    return points, dict(stamp=stamp, frame=frame, width=width, height=height,
                        total=total, valid=len(valid), preview=len(points), dense=dense,
                        pointStep=point_step, rowStep=row_step, fields=fields, bounds=bounds, pointDetails=names)


def read_imu(raw):
    reader = Cdr(raw)
    stamp, frame = reader.header()
    orientation = reader.vector(4)
    orientation_cov = reader.vector(9)
    gyro = reader.vector(3)
    gyro_cov = reader.vector(9)
    accel = reader.vector(3)
    accel_cov = reader.vector(9)
    return dict(stamp=stamp, frame=frame, orientation=orientation, gyro=gyro, accel=accel,
                orientationCov=orientation_cov, gyroCov=gyro_cov, accelCov=accel_cov)


def read_tf(raw):
    reader = Cdr(raw)
    count = reader.read("I")
    if count > 4096:
        raise ValueError("TFMessage 变换数量超出上限")
    result = []
    for _ in range(count):
        stamp, parent = reader.header()
        child = reader.string()
        result.append(dict(stamp=stamp, parent=parent, child=child, xyz=reader.vector(3), xyzw=reader.vector(4)))
    return result


def open_db(path):
    conn = sqlite3.connect(f"{path.as_uri()}?mode=ro", uri=True, timeout=2)
    conn.execute("PRAGMA query_only=ON")
    deadline = time.monotonic() + 15
    conn.set_progress_handler(lambda: int(time.monotonic() > deadline), 20_000)
    return closing(conn)


@dataclass
class Segment:
    path: Path
    ids: array = field(default_factory=lambda: array("q"))
    times: array = field(default_factory=lambda: array("q"))


@dataclass
class Topic:
    name: str
    type: str
    serialization: str
    segments: list[Segment] = field(default_factory=list)

    def times(self):
        return np.sort(np.concatenate([np.asarray(s.times) for s in self.segments]))

    def adjacent_times(self, stamp):
        previous, following = None, None
        for segment in self.segments:
            before = bisect_left(segment.times, stamp)
            after = bisect_right(segment.times, stamp)
            if before and (previous is None or segment.times[before - 1] > previous):
                previous = segment.times[before - 1]
            if after < len(segment.times) and (following is None or segment.times[after] < following):
                following = segment.times[after]
        return previous, following

    def messages(self, target, limit):
        keys = []
        for s in self.segments:
            i = bisect_left(s.times, target)
            low = max(0, i - limit)
            high = min(len(s.ids), i + limit)
            keys.extend((abs(s.times[j] - target), s.times[j], s.path, s.ids[j]) for j in range(low, high))
        selected = sorted(keys)[:limit]
        groups = defaultdict(list)
        for _, _, path, key in selected:
            groups[path].append(key)
        result = []
        for path, ids in groups.items():
            with open_db(path) as conn:
                sql = ("SELECT timestamp, data FROM messages WHERE length(data) <= ? AND id IN ("
                       + ",".join("?" for _ in ids) + ")")
                result.extend(conn.execute(sql, (MAX_MESSAGE, *ids)))
        if len(result) != len(selected):
            raise ValueError("录包消息已变更或单条消息超过 64 MiB")
        return sorted(result, key=lambda row: row[0])


class Bag:
    def __init__(self, root):
        self.root = root
        self.topics = {}
        self.sizes = {}
        files = sorted(root.glob("*.db3"))
        if not files or not (root / "metadata.yaml").is_file() or len(files) > 128:
            raise ValueError("需要已保存的 ROS 2 SQLite 录包目录（metadata.yaml 和 db3）")
        seen = 0
        for path in files:
            self.sizes[path.name] = path.stat().st_size
            with open_db(path) as conn:
                segments = {}
                for local_id, name, kind, encoding in conn.execute(
                    "SELECT id, name, type, serialization_format FROM topics"
                ):
                    topic = self.topics.setdefault(name, Topic(name, kind, encoding))
                    if (topic.type, topic.serialization) != (kind, encoding):
                        raise ValueError(f"录包分片中的话题类型冲突 {name}")
                    segment = Segment(path)
                    topic.segments.append(segment)
                    segments[local_id] = segment
                for mid, timestamp, local_id in conn.execute(
                    "SELECT id, timestamp, topic_id FROM messages ORDER BY timestamp, id"
                ):
                    seen += 1
                    if seen > MAX_MESSAGES:
                        raise ValueError("录包超过本地索引上限 400 万条消息")
                    segment = segments[local_id]
                    segment.ids.append(mid)
                    segment.times.append(timestamp)
        self.summary = []
        first, last = [], []
        for topic in self.topics.values():
            times = topic.times()
            item = dict(name=topic.name, type=topic.type, serialization=topic.serialization, count=len(times),
                        first=None, last=None, hz=None, maxGap=None, p95Gap=None, gapSeries=[])
            if len(times):
                first.append(int(times[0]))
                last.append(int(times[-1]))
                item.update(first=float(times[0]) / 1e6, last=float(times[-1]) / 1e6)
            if len(times) > 1:
                gaps = np.diff(times) / 1e6
                if int(times[-1]) > int(times[0]):
                    item["hz"] = (len(times) - 1) * 1e9 / int(times[-1] - times[0])
                # Use the largest interval in each bucket so a brief outage remains visible.
                for bucket in np.array_split(gaps, min(len(gaps), 300)):
                    item["gapSeries"].append(float(np.max(bucket)))
                item.update(maxGap=float(np.max(gaps)), p95Gap=float(np.quantile(gaps, .95)))
            self.summary.append(item)
        if not first:
            raise ValueError("录包中没有消息")
        self.start, self.end = min(first), max(last)

    def describe(self):
        return dict(name=self.root.parent.name if self.root.name == "bag" else self.root.name,
                    directory=str(self.root), files=self.sizes, topics=self.summary,
                    duration=(self.end - self.start) / 1e9, start=self.start / 1e6)

    def read(self, name, offset, kind, limit):
        topic = self.topics.get(name)
        if not topic or topic.type != kind or topic.serialization != "cdr":
            raise ValueError("话题、消息类型或 CDR 编码与该查看方式不匹配")
        return topic.messages(self.start + round(offset * 1e9), limit)
