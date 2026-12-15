import json
import math
import re
from pathlib import Path

from core.model import Frame, Recording


def load(directory: str) -> Recording:
    root = Path(directory).expanduser().resolve(strict=True)
    graphs = [p for p in root.glob("maps/*/graph/graph.json") if p.is_file()]
    if (root / "graph/graph.json").is_file():
        graphs = [root / "graph/graph.json"]
        if root.parent.name == "maps":
            root = root.parent.parent
    if len(graphs) != 1:
        raise ValueError(
            "请选取含单幅地图的运行目录，或直接选择含 graph/graph.json 的地图目录"
        )
    graph = graphs[0]
    folder = graph.parents[1]
    if graph.stat().st_size > 128 * 1024**2:
        raise ValueError("图文件超过 128 MiB")
    data = json.loads(graph.read_bytes())
    cloud_dirs = [
        folder / "frame_data/clouds",
        root / "SLAM_DATA" / folder.name / "frame_data/clouds",
        root / "maps/SLAM_DATA" / folder.name / "frame_data/clouds",
    ]
    frames, clouds, seen = [], {}, set()
    for node in data["nodes"]:
        if node.get("node_type") != "keyframe":
            continue
        k, t = int(node["id"]), int(node["timestamp"])
        if k in seen:
            raise ValueError("重复关键帧编号，暂不支持多轨迹图")
        seen.add(k)
        p = list(map(float, node["pose"]["translation"]))
        q = list(map(float, node["pose"]["rotation"]))
        if (
            len(p) != 3
            or not all(map(math.isfinite, p + q))
            or abs(math.hypot(*q) - 1) > 0.01
        ):
            raise ValueError(f"KF {k} 位姿异常")
        x, y, z, w = q
        yaw = math.degrees(math.atan2(2 * (w * z + x * y), 1 - 2 * (y * y + z * z)))
        for d in cloud_dirs:
            file = d / f"{t}.pcd"
            if file.is_file():
                clouds[k] = file
                break
        frames.append(Frame(k, t, p, q, round(yaw, 4), k in clouds))
    if not frames:
        raise ValueError("图中没有关键帧")
    frames.sort(key=lambda f: f.time)
    edges = {
        (int(e["from_node"]["id"]), int(e["to_node"]["id"])): e.get("level")
        for e in data.get("edges", [])
        if e["type"] == "loop"
    }
    log = next(
        (root / name for name in ("node.log", "slam3d.log") if (root / name).is_file()),
        None,
    )
    version = root / "version.txt"
    match = (
        re.search(r"git ([a-f0-9]{7,40})", version.read_text()[:512])
        if version.is_file()
        else None
    )
    global_map = folder / "3D/global.pcd"
    return Recording(
        root,
        folder.name,
        match[1] if match else "",
        frames,
        edges,
        log,
        global_map if global_map.is_file() else None,
        clouds,
    )
