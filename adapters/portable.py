"""Portable trajectories with optional map, scans and explicit loop attempts."""

import json
import math
from decimal import Decimal, InvalidOperation
from pathlib import Path
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field

from core.model import Frame, Recording


class Entry(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True, allow_inf_nan=False)
    old: int
    new: int
    status: Literal[
        "rejected",
        "passed",
        "pending",
        "suppressed",
        "active",
        "suspended",
        "quarantined",
        "incomplete",
        "unknown",
    ]
    phase: Literal["online", "audit", "save", "unspecified"] = "unspecified"
    score: float | None = Field(None, ge=0, le=1)
    threshold: float | None = Field(None, ge=0, le=1)
    reason: str = ""
    fov_deg: float | None = Field(None, ge=0, le=180)
    center_distance_m: float | None = Field(None, ge=0)
    ndt_fitness: float | None = Field(None, ge=0)
    ndt_converged: bool | None = None


def detect(path: Path):
    if path.is_file():
        if path.suffix.lower() not in (".txt", ".tum"):
            raise ValueError("请选择结果目录或 TUM 轨迹文件")
        return path
    options = [
        path / name
        for name in ("trajectory.tum", "trajectory.txt")
        if (path / name).is_file()
    ]
    if len(options) > 1:
        raise ValueError("发现多份轨迹，请只保留一种命名或直接输入具体轨迹的路径")
    return options[0] if options else None


def load(path: Path, trajectory: Path) -> Recording:
    combined = path.is_dir()
    root = trajectory.parent
    if trajectory.stat().st_size > 64 * 1024**2:
        raise ValueError("轨迹文件超过 64 MiB")
    frames, clouds = [], {}
    has_scans = combined and (root / "clouds").is_dir()
    with trajectory.open(encoding="utf-8-sig") as stream:
        for n, line in enumerate(stream, 1):
            fields = line.partition("#")[0].split()
            if not fields:
                continue
            try:
                if len(fields) != 8:
                    raise ValueError("需要秒时间戳、XYZ、四元数 xyzw 共 8 列")
                time = Decimal(fields[0])
                if not time.is_finite() or abs(time) > Decimal("1e11"):
                    raise ValueError("时间戳应为秒，不能直接输入毫秒或纳秒")
                t = round(time * 1000)
                if frames and t <= frames[-1].time:
                    raise ValueError("时间戳换算为毫秒后必须严格递增")
                values = list(map(float, fields[1:]))
                if not all(map(math.isfinite, values)):
                    raise ValueError("位姿中有非有限值")
                pose = values[:3]
                norm = math.hypot(*values[3:])
                if abs(norm - 1) > 0.01:
                    raise ValueError("四元数未归一化")
                rotation = [v / norm for v in values[3:]]
                x, y, z, w = rotation
                yaw = math.degrees(
                    math.atan2(2 * (w * z + x * y), 1 - 2 * (y * y + z * z))
                )
            except (InvalidOperation, ValueError) as exc:
                raise ValueError(f"{trajectory.name} 第 {n} 行无效，{exc}") from exc
            k = len(frames)
            if k >= 100000:
                raise ValueError("单次预览最多 10 万个位姿")
            file = root / "clouds" / f"{k}.pcd"
            if has_scans and file.is_file():
                clouds[k] = file
            frames.append(Frame(k, t, pose, rotation, round(yaw, 4), k in clouds))
    if not frames:
        raise ValueError("轨迹中没有位姿")

    def companion(name):
        file = root / name
        return file if combined and file.is_file() else None

    return Recording(
        path,
        root.name if combined else path.stem,
        "",
        frames,
        {},
        companion("loops.jsonl"),
        companion("global.pcd"),
        clouds,
        format="tum",
    )


def analyze(recording: Recording):
    events, raw = [], {}
    if recording.log:
        if recording.log.stat().st_size > 32 * 1024**2:
            raise ValueError("回环文件超过 32 MiB")
        with recording.log.open(encoding="utf-8-sig") as stream:
            for n, line in enumerate(stream, 1):
                if not line.strip():
                    continue
                try:
                    row = Entry.model_validate(json.loads(line))
                    if not 0 <= row.old < row.new < len(recording.frames):
                        raise ValueError("需满足 0 ≤ old < new < 轨迹位姿数")
                    if row.ndt_converged is not None and row.ndt_fitness is None:
                        raise ValueError("提供 ndt_converged 时需要 ndt_fitness")
                except ValueError as exc:
                    raise ValueError(f"loops.jsonl 第 {n} 行无效，{exc}") from exc
                a, b = recording.frames[row.old], recording.frames[row.new]
                match = (
                    None
                    if row.status in ("incomplete", "unknown")
                    else row.status != "rejected"
                )
                stages = {}
                if row.ndt_fitness is not None:
                    stages["ndt"] = {
                        "score": row.ndt_fitness,
                        "converged": row.ndt_converged,
                        "ms": None,
                    }
                raw[n] = line.rstrip()
                events.append(
                    {
                        "id": len(events),
                        "old": row.old,
                        "new": row.new,
                        "line": n,
                        "lines": [n],
                        "phase": row.phase,
                        "status": row.status,
                        "score": row.score,
                        "threshold": row.threshold,
                        "heading": row.fov_deg,
                        "centerDistance": row.center_distance_m,
                        "yaw": round(abs((a.yaw - b.yaw + 180) % 360 - 180), 3),
                        "match": match,
                        "reason": row.reason,
                        "stages": stages,
                        "shifts": [],
                        "duplicates": 0,
                        "history": [],
                        "poseSource": "轨迹",
                    }
                )
    return {
        "events": events,
        "batches": {},
        "log": recording.log.name if recording.log else None,
    }, raw
