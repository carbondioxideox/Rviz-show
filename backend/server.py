import base64
from collections import OrderedDict
import json
import math
import re
import secrets
import shutil
import sqlite3
import struct
import subprocess
from dataclasses import asdict
from pathlib import Path
from threading import BoundedSemaphore, Lock

from fastapi import FastAPI, HTTPException, Request, Response
from fastapi.responses import JSONResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel

from adapters import bag, native, pcd, reader, stages
from backend import loop_replay
from core.plugins import PARSERS, discover

ROOT = Path(__file__).resolve().parents[1]
app = FastAPI(docs_url=None, redoc_url=None, openapi_url=None)
DEFAULT = ROOT / ".local/dataset"
RELATED_RUNS = ROOT / ".local/related_runs"
sessions = {}
session_keys = OrderedDict()
lock = Lock()
opens = Lock()
decoders = BoundedSemaphore(2)
default_path = None
MAX_SESSIONS = 6


@app.middleware("http")
async def local_only(request: Request, call_next):
    host = request.headers.get("host", "")
    if not re.fullmatch(r"(?:localhost|127\.0\.0\.1)(?::\d+)?", host):
        return Response(status_code=403)
    if request.url.path.startswith("/api/") and (
        request.headers.get("origin", "http://" + host) != "http://" + host
        or request.headers.get("x-analyzer") != "1"
    ):
        return Response(status_code=403)
    response = await call_next(request)
    response.headers["Cache-Control"] = "no-store"
    response.headers["X-Frame-Options"] = "DENY"
    response.headers["Content-Security-Policy"] = (
        "default-src 'self'; style-src 'self' 'unsafe-inline'; img-src 'self' data: blob:; object-src 'none'; frame-ancestors 'none'"
    )
    return response


@app.get("/api/health")
def health():
    return {"app": "slam-analyzer", "version": "0.2.0"}


class OpenRequest(BaseModel):
    path: str = ""


def related_runs(source):
    try:
        if not RELATED_RUNS.is_file() or RELATED_RUNS.stat().st_size > 16_384:
            return []
        directories = RELATED_RUNS.read_text().splitlines()[:16]
    except (OSError, UnicodeError):
        return []
    results = []
    for path in dict.fromkeys(directories):
        if not path.strip():
            continue
        try:
            root = Path(path.strip()).expanduser().resolve(strict=True)
            manifest = root / "run.json"
            if manifest.stat().st_size > 16_384:
                continue
            identity = stages.RunInfo.model_validate_json(manifest.read_bytes())
            if identity.source_bag and Path(identity.source_bag).resolve() == source:
                results.append({"directory": str(root), "algorithm": identity.algorithm, "version": identity.version})
        except (OSError, RuntimeError, ValueError):
            continue
    return results


class Session:
    def __init__(self, path):
        self.id = secrets.token_hex(8)
        root = Path(path)
        self.bag = bag.Bag(root) if root.is_dir() and (root / "metadata.yaml").is_file() else None
        if self.bag:
            return
        self.data = reader.load(path)
        self.identity, self.stages, self.stage_clouds, self.configs = stages.read_stages(self.data)
        self.native = native.diagnose(self.data.log) if self.data.format == "slam3d" else {}
        self.native_poses = native.lio_poses(self.data.clouds, self.data.frames) if self.data.format == "slam3d" else {}
        floor_root = self.data.global_map.parent.parent / "2D" if self.data.global_map and self.data.format == "slam3d" else None
        self.floors = {p.stem: p for p in sorted(floor_root.glob("*.pgm")) if p.is_file()} if floor_root else {}
        focus = DEFAULT.with_name("initial_kf")
        self.focus = (
            focus.read_text().strip()
            if focus.exists()
            and DEFAULT.exists()
            and DEFAULT.read_text().strip() == path
            else None
        )
        self.plugins = {}
        self.raw = {}
        for manifest in discover():
            key = manifest["id"]
            model, self.raw[key] = PARSERS[key][self.data.format](self.data)
            self.plugins[key] = {**manifest, **model}

    def describe(self):
        if self.bag:
            return {"id": self.id, "format": "rosbag2", **self.bag.describe(), "runs": related_runs(self.bag.root)}
        d = self.data
        replay_profile = loop_replay.profile_for(self)
        return {
            "id": self.id,
            "focus": self.focus,
            "name": d.name,
            "format": d.format,
            "version": d.version,
            "directory": str(d.root),
            "frames": [asdict(f) for f in d.frames],
            "globalMap": bool(d.global_map),
            "plugins": self.plugins,
            "identity": self.identity,
            "stages": self.stages,
            "stageNames": stages.STAGES,
            "configFiles": list(self.configs),
            "native": self.native,
            "nativePoses": self.native_poses,
            "floors": list(self.floors),
            "loopReplay": replay_profile.defaults.model_dump() if replay_profile else None,
        }


@app.post("/api/choose")
def choose():
    if not shutil.which("zenity"):
        raise HTTPException(400, "未安装 zenity，请直接输入运行目录")
    try:
        result = subprocess.run(
            ["zenity", "--file-selection", "--directory", "--title=选择建图结果目录"],
            check=False,
            capture_output=True,
            text=True,
            timeout=180,
        )
    except subprocess.TimeoutExpired:
        raise HTTPException(408, "目录选择超时")
    return {"path": result.stdout.rstrip("\n")}


@app.post("/api/open")
def load(body: OpenRequest):
    path = body.path or default_path or (DEFAULT.read_text().strip() if DEFAULT.exists() else "")
    if not path:
        return None
    with opens:
        try:
            root = Path(path).expanduser().resolve(strict=True)
            tracked = [root, RELATED_RUNS, loop_replay.PROFILE]
            if root.is_dir():
                tracked += list(root.glob("*.db3")) + list(root.glob("maps/*/graph/graph.json"))
                tracked += [root / p for p in ("graph/graph.json", "metadata.yaml", "slam3d.log", "node.log",
                             "trajectory.tum", "trajectory.txt", "loops.jsonl", "stages.jsonl", "run.json",
                             "default.yaml", "DI100.yaml", "effective.yaml", "parameters.yaml")]
            sig = tuple((str(p), stat.st_size, stat.st_mtime_ns)
                        for p in sorted(set(tracked)) if p.exists() and (stat := p.stat()))
            with lock:
                identifier = session_keys.get(sig)
                if identifier:
                    session_keys.move_to_end(sig)
                    return sessions[identifier][1]
            session = Session(str(root))
            response = JSONResponse(session.describe())
        except (
            OSError,
            ValueError,
            TypeError,
            KeyError,
            IndexError,
            AttributeError,
            sqlite3.Error,
        ) as err:
            raise HTTPException(
                400, f"无法载入数据，请检查目录和日志格式。{err}"
            ) from err
        with lock:
            sessions[session.id] = (session, response)
            session_keys[sig] = session.id
            if len(session_keys) > MAX_SESSIONS:
                _, old = session_keys.popitem(last=False)
                sessions.pop(old)
        return response


def selected(sid):
    with lock:
        result = sessions.get(sid)
    if result is None:
        raise HTTPException(409, "数据会话已过期，请重新打开当前目录")
    return result[0]


@app.get("/api/{sid}/cloud/{key}")
def cloud(sid: str, key: str):
    session = selected(sid)
    if session.bag:
        raise HTTPException(404, "请使用录包点云接口")
    d = session.data
    path = (
        d.global_map
        if key == "global"
        else d.clouds.get(int(key))
        if key.isdecimal()
        else None
    )
    return cloud_response(path)


def cloud_response(path):
    if not path:
        raise HTTPException(404, "没有对应点云")
    try:
        with decoders:
            points = pcd.xyz(path)
        if not len(points):
            raise ValueError("没有有效 XYZ")
    except (OSError, ValueError, KeyError, IndexError, struct.error) as err:
        raise HTTPException(422, f"点云不可读。{err}") from err
    return Response(points.tobytes(), media_type="application/octet-stream")


@app.get("/api/{sid}/evidence/{plugin}/{index}")
def evidence(sid: str, plugin: str, index: int):
    s = selected(sid)
    if s.bag:
        raise HTTPException(404, "录包没有算法结果日志")
    events = s.plugins.get(plugin, {}).get("events", [])
    if not 0 <= index < len(events):
        raise HTTPException(404, "无此记录")
    return JSONResponse(
        [{"n": n, "text": s.raw[plugin][n]} for n in events[index]["lines"]]
    )


@app.get("/api/{sid}/search/{frame}")
def search_evidence(sid: str, frame: int):
    s = selected(sid)
    plugin = "loop_closure"
    record = getattr(s, "plugins", {}).get(plugin, {}).get("searches", {}).get(frame)
    if record is None:
        raise HTTPException(404, "未记录该帧的候选检索")
    return {"n": record["line"], "text": s.raw[plugin][record["line"]]}


@app.get("/api/{sid}/stage-cloud/{index}")
def stage_cloud(sid: str, index: int, kind: str = "output"):
    return cloud_response(getattr(selected(sid), "stage_clouds", {}).get((index, kind)))


@app.post("/api/{sid}/loop-replay")
def run_loop_replay(sid: str, body: loop_replay.JobRequest):
    return loop_replay.run(selected(sid), body)


@app.get("/api/{sid}/loop-replay/{job}/{variant}/{stage}/{role}")
def loop_replay_cloud(sid: str, job: str, variant: loop_replay.Variant, stage: loop_replay.Stage, role: loop_replay.Role):
    return cloud_response(loop_replay.cloud(selected(sid), job, variant, stage, role))


@app.get("/api/{sid}/loop-replay/{job}")
def loop_replay_report(sid: str, job: str):
    return loop_replay.report(selected(sid), job)


@app.get("/api/{sid}/configuration/{name}")
def configuration(sid: str, name: str):
    config = getattr(selected(sid), "configs", {}).get(name)
    if config is None:
        raise HTTPException(404, "未保存配置")
    return {"text": config}


@app.get("/api/{sid}/floor/{name}")
def floor(sid: str, name: str):
    path = getattr(selected(sid), "floors", {}).get(name)
    if path is None:
        raise HTTPException(404, "未保存该层栅格")
    try:
        with decoders:
            image, meta = native.floor_preview(path)
            config = path.with_suffix(".yaml")
            if config.is_file() and config.stat().st_size <= 32_768:
                meta["yaml"] = config.read_text(errors="replace")
            headers = {"X-Floor-Info": base64.b64encode(json.dumps(meta).encode()).decode()}
            return Response(image.tobytes(), media_type="application/octet-stream", headers=headers)
    except (OSError, ValueError) as exc:
        raise HTTPException(422, f"栅格不可读，{exc}") from exc


def recording_bag(sid, offset):
    session = selected(sid)
    if not session.bag:
        raise HTTPException(404, "当前输入不是 ROS 2 录包")
    if not math.isfinite(offset) or not 0 <= offset <= session.bag.describe()["duration"]:
        raise HTTPException(422, "时间超出录包范围")
    return session.bag


@app.get("/api/{sid}/bag/cloud")
def bag_cloud(sid: str, topic: str, offset: float, details: bool = False):
    recording = recording_bag(sid, offset)
    try:
        with decoders:
            rows = recording.read(topic, offset, bag.PCD, 1)
            if not rows:
                raise ValueError("话题没有点云")
            stamp, raw = rows[0]
            points, info = bag.read_cloud(raw, point_details=details)
            info["offset"] = (stamp - recording.start) / 1e9
            previous, following = recording.topics[topic].adjacent_times(stamp)
            info["previousOffset"] = (previous - recording.start) / 1e9 if previous is not None else None
            info["nextOffset"] = (following - recording.start) / 1e9 if following is not None else None
            meta = base64.b64encode(json.dumps(info).encode("utf-8")).decode("ascii")
            return Response(points.tobytes(), media_type="application/octet-stream", headers={"X-Cloud-Info": meta})
    except (ValueError, OSError, sqlite3.Error, struct.error) as exc:
        raise HTTPException(422, f"点云不可读，{exc}") from exc


@app.get("/api/{sid}/bag/imu")
def bag_imu(sid: str, topic: str, offset: float):
    recording = recording_bag(sid, offset)
    try:
        with decoders:
            result = []
            for stamp, data in recording.read(topic, offset, bag.IMU, 241):
                decoded = bag.read_imu(data)
                decoded["offset"] = (stamp - recording.start) / 1e9
                for key in ("gyro", "accel", "orientation", "gyroCov", "accelCov", "orientationCov"):
                    decoded[key] = [v if math.isfinite(v) else None for v in decoded[key]]
                result.append(decoded)
            return result
    except (ValueError, OSError, sqlite3.Error, struct.error) as exc:
        raise HTTPException(422, f"IMU 不可读，{exc}") from exc


@app.get("/api/{sid}/bag/tf")
def bag_tf(sid: str, topic: str):
    recording = recording_bag(sid, 0)
    try:
        with decoders:
            result = []
            for stamp, raw in recording.read(topic, 0, bag.TF, 32):
                for transform in bag.read_tf(raw):
                    if not all(math.isfinite(v) for v in transform["xyz"] + transform["xyzw"]):
                        continue
                    result.append({**transform, "offset": (stamp - recording.start) / 1e9})
            return result
    except (ValueError, OSError, sqlite3.Error, struct.error) as exc:
        raise HTTPException(422, f"TF 不可读，{exc}") from exc


app.mount(
    "/", StaticFiles(directory=ROOT / "frontend/dist", html=True, check_dir=False)
)
