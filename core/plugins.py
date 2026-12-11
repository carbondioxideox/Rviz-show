"""Only bundled, explicitly trusted parsers may run. Manifests contain data, not code."""

import json
from pathlib import Path

from adapters import portable
from plugins.loop_closure.parse import analyze

PARSERS = {"loop_closure": {"slam3d": analyze, "tum": portable.analyze}}


def discover():
    for path in sorted(
        (Path(__file__).resolve().parents[1] / "plugins").glob("*/plugin.json")
    ):
        manifest = json.loads(path.read_text())
        if manifest["id"] == path.parent.name and manifest["id"] in PARSERS:
            yield manifest
