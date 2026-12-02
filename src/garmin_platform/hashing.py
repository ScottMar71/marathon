"""Stable hashes for raw Garmin payloads."""

from __future__ import annotations

import hashlib
import json
from typing import Any


def payload_sha256(payload: Any) -> str:
    body = json.dumps(payload, sort_keys=True, separators=(",", ":"), default=str)
    return hashlib.sha256(body.encode()).hexdigest()


def bytes_sha256(blob: bytes) -> str:
    return hashlib.sha256(blob).hexdigest()
