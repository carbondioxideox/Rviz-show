"""Select a format without guessing the time unit or mixing independent recordings."""

from pathlib import Path

from adapters import portable, slam3d


def load(directory: str):
    path = Path(directory).expanduser().resolve(strict=True)
    if path.is_dir() and (
        (path / "graph/graph.json").is_file()
        or any(path.glob("maps/*/graph/graph.json"))
    ):
        return slam3d.load(str(path))
    trajectory = portable.detect(path)
    if trajectory:
        return portable.load(path, trajectory)
    raise ValueError(
        "未找到 SLAM3D 图或 trajectory.tum / trajectory.txt。可直接输入 TUM 文件路径。"
    )
