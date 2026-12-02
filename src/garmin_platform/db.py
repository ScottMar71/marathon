"""Postgres connection helper."""

from __future__ import annotations

from psycopg import Connection, connect

from garmin_platform.config import Settings


def connect_db(settings: Settings) -> Connection:
    return connect(settings.database_url)
