"""Write an independent portable preview, never modify the source recording."""

import argparse
import json
import shutil
from pathlib import Path

from adapters.slam3d import load
from plugins.loop_closure.parse import analyze


def export(source: str, destination: Path, include_clouds: bool):
    data = load(source)
    events = analyze(data)[0]["events"]
    ids = {f.id: k for k, f in enumerate(data.frames)}
    if len({f.time for f in data.frames}) != len(data.frames):
        raise ValueError("同一毫秒的多帧轨迹无法直接导出")
    if any(
        e["old"] not in ids or e["new"] not in ids or ids[e["old"]] >= ids[e["new"]]
        for e in events
    ):
        raise ValueError("回环端点不在轨迹内或时间顺序有误")
    destination.mkdir(parents=True, exist_ok=False)
    with (destination / "trajectory.tum").open("x") as stream:
        for f in data.frames:
            stream.write(f"{f.time / 1000:.3f} " + " ".join(map(str, f.p + f.q)) + "\n")
    with (destination / "loops.jsonl").open("x") as stream:
        for e in events:
            if e["phase"] == "graph":
                continue
            ndt = e["stages"].get("ndt", {})
            row = {
                "old": ids[e["old"]],
                "new": ids[e["new"]],
                "phase": e["phase"],
                "status": "pending" if e["status"] == "restored" else e["status"],
                "score": e["score"],
                "threshold": e["threshold"],
                "reason": e["reason"],
                "fov_deg": e["heading"],
                "center_distance_m": e.get("centerDistance"),
                "ndt_fitness": ndt.get("score"),
                "ndt_converged": ndt.get("converged")
                if ndt.get("score") is not None
                else None,
            }
            stream.write(json.dumps(row, ensure_ascii=False, allow_nan=False) + "\n")
    if include_clouds:
        if data.global_map:
            shutil.copyfile(data.global_map, destination / "global.pcd")
        if data.clouds:
            (destination / "clouds").mkdir()
            for k, file in data.clouds.items():
                shutil.copyfile(file, destination / "clouds" / f"{ids[k]}.pcd")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(
        description="导出 TUM 轨迹和按时间排序的配准尝试摘要"
    )
    parser.add_argument("source")
    parser.add_argument("destination", type=Path)
    parser.add_argument(
        "--clouds", action="store_true", help="同时复制地图和关键帧点云"
    )
    args = parser.parse_args()
    export(args.source, args.destination, args.clouds)
