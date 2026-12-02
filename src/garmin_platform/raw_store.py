"""Write immutable raw JSON and activity ZIPs under data/raw."""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any


def write_json(data_dir: Path, resource: str, sha256: str, payload: Any) -> Path:
    path = data_dir / "raw" / "json" / resource / f"{sha256}.json"
    if path.exists():
        return path
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(payload, indent=2, default=str) + "\n")
    return path


def write_fit_zip(data_dir: Path, activity_id: int, sha256: str, blob: bytes) -> Path:
    path = data_dir / "raw" / "fit" / str(activity_id) / f"{sha256}.zip"
    if path.exists():
        return path
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(blob)
    return path
