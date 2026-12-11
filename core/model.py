from dataclasses import dataclass
from pathlib import Path


@dataclass(frozen=True)
class Frame:
    id: int
    time: int  # sensor timestamp, milliseconds
    p: list[float]
    q: list[float]  # xyzw
    yaw: float
    cloud: bool


@dataclass
class Recording:
    root: Path
    name: str
    version: str
    frames: list[Frame]
    edges: dict[tuple[int, int], int | None]
    log: Path | None
    global_map: Path | None
    clouds: dict[int, Path]
    format: str = "slam3d"
