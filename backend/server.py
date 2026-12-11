import re
import secrets
import shutil
import struct
import subprocess
from dataclasses import asdict
from pathlib import Path
from threading import Lock

from fastapi import FastAPI, HTTPException, Request, Response
from fastapi.responses import JSONResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel

from adapters import pcd, reader
from core.plugins import PARSERS, discover

ROOT = Path(__file__).resolve().parents[1]
app = FastAPI(docs_url=None, redoc_url=None, openapi_url=None)
DEFAULT = ROOT / ".local/dataset"
current = None
lock = Lock()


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
    return {"app": "slam-analyzer", "version": "0.1.2"}


class OpenRequest(BaseModel):
    path: str = ""


class Session:
    def __init__(self, path):
        self.id = secrets.token_hex(8)
        self.data = reader.load(path)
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
        d = self.data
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
    global current
    with lock:
        if not body.path and current:
            return JSONResponse(current.describe())
        path = body.path or (DEFAULT.read_text().strip() if DEFAULT.exists() else "")
        if not path:
            return None
        try:
            session = Session(path)
            response = JSONResponse(session.describe())
        except (
            OSError,
            ValueError,
            TypeError,
            KeyError,
            IndexError,
            AttributeError,
        ) as err:
            raise HTTPException(
                400, f"无法载入数据，请检查目录和日志格式。{err}"
            ) from err
        current = session
        return response


def selected(sid):
    s = current
    if not s or s.id != sid:
        raise HTTPException(409, "数据已切换，请刷新页面")
    return s


@app.get("/api/{sid}/cloud/{key}")
def cloud(sid: str, key: str):
    d = selected(sid).data
    path = (
        d.global_map
        if key == "global"
        else d.clouds.get(int(key))
        if key.isdecimal()
        else None
    )
    if not path:
        raise HTTPException(404, "没有对应点云")
    try:
        points = pcd.xyz(path)
        if not len(points):
            raise ValueError("没有有效 XYZ")
    except (OSError, ValueError, KeyError, IndexError, struct.error) as err:
        raise HTTPException(422, f"点云不可读。{err}") from err
    return Response(points.tobytes(), media_type="application/octet-stream")


@app.get("/api/{sid}/evidence/{plugin}/{index}")
def evidence(sid: str, plugin: str, index: int):
    s = selected(sid)
    events = s.plugins.get(plugin, {}).get("events", [])
    if not 0 <= index < len(events):
        raise HTTPException(404, "无此记录")
    return JSONResponse(
        [{"n": n, "text": s.raw[plugin][n]} for n in events[index]["lines"]]
    )


app.mount(
    "/", StaticFiles(directory=ROOT / "frontend/dist", html=True, check_dir=False)
)
