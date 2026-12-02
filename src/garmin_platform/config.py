"""Load local settings. The API key is never read into this model."""

from __future__ import annotations

import os
from datetime import date
from pathlib import Path

from pydantic import BaseModel, Field

DEFAULT_KEY_FILE = Path.home() / ".config" / "garmin" / "connect-personal-api-key"


class ConfigError(Exception):
    """Raised when local configuration is missing or invalid."""


class Settings(BaseModel):
    database_url: str
    backfill_start: date = date(2018, 1, 1)
    key_expires_on: date | None = None
    key_file: Path = Field(default_factory=lambda: DEFAULT_KEY_FILE)
    data_dir: Path = Path("data")
    request_interval_seconds: float = 1.0
    project_root: Path = Path(".")


def load_settings(root: Path | None = None) -> Settings:
    """Load settings from the project `.env` file, then the process environment."""
    project_root = (root or Path.cwd()).resolve()
    file_values = _read_env_file(project_root / ".env")
    database_url = _pick("DATABASE_URL", file_values)
    if not database_url:
        raise ConfigError("DATABASE_URL is missing. Copy .env.example to .env.")
    data_dir = Path(_pick("DATA_DIR", file_values, "data") or "data")
    if not data_dir.is_absolute():
        data_dir = project_root / data_dir
    key_file = Path(_pick("GARMIN_KEY_FILE", file_values, str(DEFAULT_KEY_FILE)) or DEFAULT_KEY_FILE)
    return Settings(
        database_url=database_url,
        backfill_start=_parse_date(_pick("BACKFILL_START", file_values), date(2018, 1, 1)),
        key_expires_on=_parse_optional_date(_pick("GARMIN_KEY_EXPIRES_ON", file_values)),
        key_file=key_file.expanduser(),
        data_dir=data_dir,
        request_interval_seconds=float(_pick("REQUEST_INTERVAL_SECONDS", file_values, "1") or "1"),
        project_root=project_root,
    )


def require_key_file(path: Path) -> Path:
    """Return the key path when it exists and is non-empty."""
    if not path.is_file():
        raise ConfigError(f"API key file is missing: {path}")
    if path.stat().st_size == 0:
        raise ConfigError(f"API key file is empty: {path}")
    return path


def _pick(name: str, file_values: dict[str, str], default: str | None = None) -> str | None:
    if os.environ.get(name, "").strip():
        return os.environ[name].strip()
    if file_values.get(name, "").strip():
        return file_values[name].strip()
    return default


def _parse_date(value: str | None, default: date) -> date:
    if not value:
        return default
    return date.fromisoformat(value)


def _parse_optional_date(value: str | None) -> date | None:
    if not value:
        return None
    return date.fromisoformat(value)


def _read_env_file(path: Path) -> dict[str, str]:
    if not path.is_file():
        return {}
    values: dict[str, str] = {}
    for line in path.read_text().splitlines():
        stripped = line.strip()
        if not stripped or stripped.startswith("#") or "=" not in stripped:
            continue
        key, raw = stripped.split("=", 1)
        values[key.strip()] = raw.strip().strip('"').strip("'")
    return values
