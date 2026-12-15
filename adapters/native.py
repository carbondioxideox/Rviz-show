"""SLAM3D stage evidence from log lines that identify their own producer."""
from collections import defaultdict, deque
import math
import re

SUMMARY = [
    ("input", re.compile(r"\b(?:TF.*(?:resolved|received)|resolved.*(?:topic|extrinsic))\b", re.I)),
    ("preprocess", re.compile(r"\bpoint cloud size filtered:\s*(?P<filtered_points>\d+)")),
    ("deskew", re.compile(r"\b(?:undistort|deskew|IMU coverage|scan boundary)\b", re.I)),
    ("odometry", re.compile(r"\[ mapping \]: In num:\s*(?P<input_points>\d+) down\s*(?P<downsampled_points>\d+) Map grid num:\s*(?P<map_grids>\d+) effect num\s*:\s*(?P<effective_points>\d+)")),
    ("odometry", re.compile(r"imu init done,.*initialization_source=(?P<imu_initialization>[A-Z_]+).*samples=(?P<imu_samples>\d+)")),
    ("graph", re.compile(r"optimize finished, loops:\s*(?P<edges>\d+), accepted:\s*(?P<accepted>\d+), active:\s*(?P<active>\d+)")),
    ("mapping", re.compile(r"(?:ONLINE_REDRAW kind=|Rebuild input saved:|map saved$)")),
    ("localization", re.compile(r"(?:Publish localization /loc_pose|lidar loc.*score=)", re.I)),
    ("relocalization", re.compile(r"(?:One-shot relocation (?:failed|succeeded)|Relocation debug dump|Global one-shot candidate)", re.I)),
    ("fusion", re.compile(r"(?:Publish mapping /loc_pose|canonical handoff|tracking source switched)", re.I)),
    ("config", re.compile(r"\[slam_config\] .*fingerprint=(?P<configuration_fingerprint>[a-f0-9]+)")),
]


def diagnose(log):
    """Bounded samples retain wall-time log provenance, never synthetic frame links."""
    views = defaultdict(lambda: deque(maxlen=60))
    counts = defaultdict(int)
    if log is None:
        return {}
    with log.open(errors="replace") as reader:
        for line_no, raw in enumerate(reader, 1):
            for stage, pattern in SUMMARY:
                match = pattern.search(raw)
                if not match:
                    continue
                item = dict(line=line_no, text=raw.rstrip()[:2400],
                            metrics={k: int(v) if v.isdecimal() else v
                                     for k, v in match.groupdict().items() if v is not None})
                counts[stage] += 1
                views[stage].append(item)
    return {stage: {"total": counts[stage], "samples": list(rows)} for stage, rows in views.items()}


def lio_poses(clouds, frames):
    """Match frame-saver poses by scan time, retaining their own local reference."""
    if not clouds:
        return {}
    folder = next(iter(clouds.values())).parent.parent
    pose_file = folder / "poses.txt"
    if not pose_file.is_file() or pose_file.stat().st_size > 64 * 1024**2:
        return {}
    wanted = {f.time: f.id for f in frames}
    result = {}
    with pose_file.open(errors="replace") as stream:
        for row in stream:
            values = row.split()
            if len(values) != 8 or not values[0].isdigit():
                continue
            frame = wanted.get(int(values[0]))
            if frame is None:
                continue
            try:
                pose = list(map(float, values[1:]))
                if all(map(math.isfinite, pose)):
                    result[frame] = pose
            except ValueError:
                continue
    return result


def floor_preview(path):
    """Read SLAM3D's saved 8-bit binary PGM, with a bounded grayscale preview."""
    import numpy as np

    if path.stat().st_size > 128 * 1024**2:
        raise ValueError("栅格图片超过 128 MiB")
    with path.open("rb") as stream:
        header = []
        for _ in range(16):
            line = stream.readline(4096)
            header.extend(line.split(b"#", 1)[0].split())
            if len(header) >= 4:
                break
        if len(header) != 4 or header[0] != b"P5" or header[3] != b"255":
            raise ValueError("需要 SLAM3D 的 8 位 P5 栅格")
        width, height = map(int, header[1:3])
        if min(width, height) <= 0 or width * height > 128 * 1024**2:
            raise ValueError("栅格宽高无效")
        data = stream.read(width * height + 1)
    if len(data) != width * height:
        raise ValueError("栅格数据长度异常")
    step = max(1, math.ceil(max(width, height) / 1400))
    image = np.frombuffer(data, dtype="u1").reshape((height, width))[::step, ::step]
    return image, dict(width=width, height=height, step=step)
