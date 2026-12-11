"""Read an XYZ preview without interpreting the other PCL fields."""

import struct
from pathlib import Path

import lzf
import numpy as np

LIMIT = 256 * 1024**2


def xyz(path: Path, budget=450_000) -> np.ndarray:
    with path.open("rb") as f:
        header = {}
        for _ in range(64):
            line = f.readline(4096).decode("ascii").strip()
            if not line or line.startswith("#"):
                continue
            key, *fields = line.split()
            header[key.upper()] = fields
            if key.upper() == "DATA":
                break
        mode = header["DATA"][0]
        names = header["FIELDS"]
        counts = list(map(int, header.get("COUNT", ["1"] * len(names))))
        sizes = list(map(int, header["SIZE"]))
        n = int(header["POINTS"][0])
        layout = list(zip(names, sizes, counts, header["TYPE"], strict=True))
        if any(s <= 0 or c <= 0 for _, s, c, _ in layout):
            raise ValueError("无效的 PCD 字段")
        stride = sum(s * c for _, s, c, _ in layout)
        size = stride * n
        if n <= 0 or not 0 < size <= LIMIT or path.stat().st_size > LIMIT:
            raise ValueError("PCD 为空或超过单文件预览上限 256 MiB")
        if mode == "binary_compressed":
            packed, unpacked = struct.unpack("<II", f.read(8))
            if unpacked != size or packed > LIMIT:
                raise ValueError("PCD 压缩头异常")
            raw = lzf.decompress(f.read(packed), size)
        elif mode == "binary":
            raw = f.read(size)
        else:
            raise ValueError(f"暂不支持 PCD 编码 {mode}")
    if not raw or len(raw) != size:
        raise ValueError("PCD 数据不完整")
    step = max(1, (n + budget - 1) // budget)
    axes = {}
    offset = 0
    for name, width, count, kind in layout:
        if name in ("x", "y", "z"):
            if kind != "F" or width not in (4, 8) or count != 1:
                raise ValueError("XYZ 应为浮点数")
            planar = mode == "binary_compressed"
            axes[name] = np.ndarray(
                (n,),
                dtype=f"<f{width}",
                buffer=raw,
                offset=offset * n if planar else offset,
                strides=(width if planar else stride,),
            )[::step]
        offset += width * count
    points = np.column_stack([axes[k] for k in "xyz"]).astype("<f4", copy=False)
    return points[np.isfinite(points).all(axis=1)]
