"""Run fixed-pair experiments on a locally registered SLAM3D snapshot."""

import json
import re
import secrets
import subprocess
from pathlib import Path
from threading import Lock
from typing import Annotated, Literal

from fastapi import HTTPException
from pydantic import BaseModel, ConfigDict, Field, model_validator


PROFILE = Path(__file__).resolve().parents[1] / ".local/loop_replay.json"
RUN_LOCK = Lock()
Variant = Literal["baseline", "trial"]
Stage = Literal["before", "ndt", "fine"]
Role = Literal["target", "source"]
STAGES = ("before", "ndt", "fine")


class Thresholds(BaseModel):
    model_config = ConfigDict(extra="forbid", allow_inf_nan=False)
    ndt: Annotated[float, Field(ge=0, le=20)]
    score: Annotated[float, Field(ge=0, le=1)]
    precheck: Annotated[float, Field(ge=0, le=1)]


class JobRequest(BaseModel):
    target: Annotated[int, Field(ge=0)]
    source: Annotated[int, Field(ge=0)]
    poseSource: Literal["frontend", "backend"] = "frontend"
    thresholds: Thresholds

    @model_validator(mode="after")
    def historical_target(self):
        if self.target >= self.source:
            raise ValueError("历史帧编号必须小于查询帧编号")
        return self


class Profile(BaseModel):
    dataset: Path
    home: Path
    container: Annotated[str, Field(pattern=r"^[a-zA-Z0-9][a-zA-Z0-9_.-]{0,99}$")]
    version: str
    defaults: Thresholds
    frontend_up: tuple[float, float, float]


def profile_for(session):
    if session.bag or session.data.format != "slam3d":
        return None
    try:
        profile = Profile.model_validate_json(PROFILE.read_bytes())
        if (profile.dataset.resolve() == session.data.root
                and profile.version == session.identity.get("version")
                and (profile.home / "build/run_loop_pair_replay").is_file()):
            return profile
    except (OSError, ValueError, RuntimeError):
        return None
    return None


def _artifact(dir_path, variant, stage, role):
    return dir_path / variant / f"{stage}_{role}.pcd"


def _replay_input(session, body, profile):
    recording = session.data
    if body.source not in recording.clouds or body.target not in recording.clouds:
        raise HTTPException(422, "这对关键帧需要两份已保存的点云")
    graph_path = recording.root / "maps" / recording.name / "graph/graph.json"
    with graph_path.open() as stream:
        graph = json.load(stream)
    tracks = graph["tracks"]
    if len(tracks) != 1:
        raise HTTPException(422, "固定帧对复跑需要单轨迹结果")
    transform = next(iter(tracks.values())).get("t_lidar_to_publish")
    if not isinstance(transform, list) or len(transform) != 16:
        raise HTTPException(422, "缺少保存点云坐标系与雷达之间的外参")
    frames = []
    for frame in recording.frames:
        pose = session.native_poses.get(frame.id)
        cloud = recording.clouds.get(frame.id)
        if pose is None:
            raise HTTPException(422, f"缺少 KF {frame.id} 的已保存前端位姿")
        container_path = "/baseline/" + str(cloud.resolve().relative_to(recording.root)) if cloud else ""
        frames.append({"id": frame.id, "time": frame.time, "frontend": pose,
                       "backend": frame.p + frame.q, "cloud": container_path})
    return {"dataset": str(recording.root), "version": profile.version,
            "target": body.target, "source": body.source, "config": "/replay/config/DI100.yaml",
            "lidarToPublish": transform, "frontendUp": profile.frontend_up, "frames": frames,
            "savedBackend": body.poseSource == "backend", "thresholds": body.thresholds.model_dump()}


def run(session, body):
    profile = profile_for(session)
    if profile is None:
        raise HTTPException(404, "此结果尚未注册固定帧对离线运行器")
    if not RUN_LOCK.acquire(blocking=False):
        raise HTTPException(409, "已有一组帧对正在复跑，请等它完成")
    try:
        inputs = _replay_input(session, body, profile)
        job = secrets.token_hex(12)
        folder = profile.home / "jobs" / job
        folder.mkdir(mode=0o700)
        (folder / "input.json").write_text(json.dumps(inputs, allow_nan=False))
        command = ["docker", "exec", "-e", "LD_LIBRARY_PATH=/replay/build:/work/install/slam3d/lib:"
                   "/reference/nav_protocol/lib:/opt/ros/humble/lib:/opt/ros/humble/lib/x86_64-linux-gnu",
                   "-e", "OPENBLAS_NUM_THREADS=1", "-e", "OMP_NUM_THREADS=1", profile.container,
                   "timeout", "-k", "3s", "45s", "/replay/build/run_loop_pair_replay", "/replay/jobs/" + job]
        with (folder / "runner.log").open("w") as log:
            process = subprocess.run(command, stdout=log, stderr=subprocess.STDOUT, timeout=52, check=False)
        if process.returncode in (124, 137):
            raise HTTPException(504, "固定帧对运行超过 45 秒，日志已保存")
        if process.returncode != 0:
            with (folder / "runner.log").open("rb") as stream:
                stream.seek(max(0, stream.seek(0, 2) - 4096))
                tail = stream.read().decode(errors="replace").strip().splitlines()
            error = tail[-1][:360] if tail else "运行器无输出"
            raise HTTPException(503, f"固定帧对运行失败。{error}")
        return report(session, job)
    except subprocess.TimeoutExpired as exc:
        raise HTTPException(504, "固定帧对运行器响应超时") from exc
    except (OSError, ValueError, KeyError) as exc:
        raise HTTPException(422, f"复跑输入或输出不可读。{exc}") from exc
    finally:
        RUN_LOCK.release()


def _job_folder(session, job):
    profile = profile_for(session)
    if profile is None or not re.fullmatch(r"[0-9a-f]{24}", job):
        raise HTTPException(404, "找不到离线复跑记录")
    folder = profile.home / "jobs" / job
    if not (folder / "result.json").is_file():
        raise HTTPException(404, "离线复跑记录未完成或不存在")
    return folder


def report(session, job):
    folder = _job_folder(session, job)
    try:
        with (folder / "input.json").open() as stream:
            inputs = json.load(stream)
        with (folder / "result.json").open() as stream:
            result = json.load(stream)
        if inputs["dataset"] != str(session.data.root) or inputs["version"] != session.identity.get("version"):
            raise HTTPException(404, "此实验属于其他建图运行")
        for variant in ("baseline", "trial"):
            result[variant]["clouds"] = [stage for stage in STAGES
                                         if all(_artifact(folder, variant, stage, role).is_file()
                                                for role in ("target", "source"))]
        return {"job": job, "target": inputs["target"], "source": inputs["source"],
                "poseSource": "backend" if inputs["savedBackend"] else "frontend", **result}
    except (OSError, ValueError, KeyError, TypeError) as exc:
        raise HTTPException(422, "本次离线复跑记录不完整") from exc


def cloud(session, job, variant, stage, role):
    folder = _job_folder(session, job)
    path = _artifact(folder, variant, stage, role)
    if not path.is_file() or not path.resolve().is_relative_to(folder.resolve()):
        raise HTTPException(404, "该步骤未生成点云")
    return path
