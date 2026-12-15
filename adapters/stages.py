"""Versioned, algorithm-independent stage evidence used by the workbench."""
import math
from pathlib import Path
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field

from adapters.pcd import LIMIT
from core.model import Recording

STAGES = {
    "input": "传感器与时序", "preprocess": "点云预处理", "deskew": "去畸变",
    "odometry": "前端里程计", "keyframe": "关键帧", "retrieval": "回环检索",
    "registration": "回环配准", "graph": "位姿图", "mapping": "地图生成",
    "localization": "定位", "relocalization": "重定位", "fusion": "融合与对外输出",
}
LIMIT_EVENTS = 30_000


class RunInfo(BaseModel):
    model_config = ConfigDict(extra="forbid")
    schema_version: Literal[1] = 1
    algorithm: str = Field(min_length=1, max_length=100)
    version: str = Field("", max_length=128)
    mode: Literal["mapping", "localization", "inspection"] = "inspection"
    source_bag: str = Field("", max_length=2048)


class Event(BaseModel):
    model_config = ConfigDict(extra="forbid", allow_inf_nan=False)
    stage: Literal["input", "preprocess", "deskew", "odometry", "keyframe", "retrieval",
                   "registration", "graph", "mapping", "localization", "relocalization", "fusion"]
    time_ms: int | None = Field(None, ge=-10**14, le=10**14)
    frame: int | None = None
    status: Literal["observed", "passed", "rejected", "skipped", "not_attempted", "disabled", "unknown"]
    text: str = Field("", max_length=4000)
    metrics: dict[str, float | str | bool | None] = Field(default_factory=dict, max_length=64)
    parameters: dict[str, float | str | bool | None] = Field(default_factory=dict, max_length=64)
    output_cloud: str | None = Field(None, max_length=256)
    input_cloud: str | None = Field(None, max_length=256)
    coordinate_frame: str = Field("", max_length=100)


def read_stages(recording: Recording):
    root = recording.root
    if not root.is_dir():
        root = root.parent
    manifest = root / "run.json"
    algorithm = "SLAM3D" if recording.format == "slam3d" else "通用轨迹"
    identity = dict(algorithm=algorithm, mode="mapping" if recording.format == "slam3d" else "inspection",
                    version=recording.version)
    if recording.root.is_dir() and manifest.is_file():
        if manifest.stat().st_size > 16_384:
            raise ValueError("run.json 超过 16 KiB")
        identity = RunInfo.model_validate_json(manifest.read_bytes()).model_dump()
    frames = {f.id: f.time for f in recording.frames}
    artifact_root = (root / "stage_clouds").resolve()
    stream_path = root / "stages.jsonl"
    items, clouds = [], {}
    if recording.root.is_dir() and stream_path.is_file():
        if stream_path.stat().st_size > 16 * 1024**2:
            raise ValueError("stages.jsonl 超过 16 MiB")
        with stream_path.open() as stream:
            for line_no, raw in enumerate(stream, 1):
                if not raw.strip():
                    continue
                try:
                    item = Event.model_validate_json(raw)
                    if len(items) >= LIMIT_EVENTS:
                        raise ValueError("超过 30,000 条阶段事件")
                    if item.frame is not None and item.frame not in frames:
                        raise ValueError("阶段事件引用不存在的帧")
                    stamp = item.time_ms if item.time_ms is not None else frames.get(item.frame)
                    if stamp is None:
                        raise ValueError("每条事件需有时间或帧号")
                    event = item.model_dump(exclude={"output_cloud", "input_cloud"})
                    event.update(id=len(items), time_ms=stamp, source=f"stages.jsonl L{line_no}",
                                 cloud=False, inputCloud=False)
                    for artifact, asset_name, available in (
                        (item.input_cloud, "input", "inputCloud"),
                        (item.output_cloud, "output", "cloud"),
                    ):
                        if not artifact:
                            continue
                        if not item.coordinate_frame:
                            raise ValueError("使用阶段点云时必须标注 coordinate_frame")
                        relative = Path(artifact)
                        if relative.is_absolute():
                            raise ValueError("阶段点云必须是 stage_clouds 下的相对路径")
                        file = (artifact_root / relative).resolve()
                        if (not artifact_root.is_relative_to(root.resolve()) or
                                not file.is_relative_to(artifact_root) or file.suffix.lower() != ".pcd"):
                            raise ValueError("阶段点云必须位于 stage_clouds 下")
                        if file.is_file() and file.stat().st_size <= LIMIT:
                            clouds[event["id"], asset_name] = file
                            event[available] = True
                        else:
                            event["artifact_missing"] = True
                    # JSON disallows non-finite values even when supplied through a flexible metric.
                    if any(isinstance(v, float) and not math.isfinite(v)
                           for v in (*item.metrics.values(), *item.parameters.values())):
                        raise ValueError("阶段指标中有非有限数")
                except (ValueError, OSError) as exc:
                    raise ValueError(f"stages.jsonl 第 {line_no} 行无效，{exc}") from exc
                items.append(event)
    configs = {}
    if recording.root.is_dir():
        for name in ("default.yaml", "DI100.yaml", "effective.yaml", "parameters.yaml"):
            file = root / name
            if file.is_file() and file.stat().st_size <= 256 * 1024:
                configs[name] = file.read_text(encoding="utf-8", errors="replace")
    return identity, items, clouds, configs
