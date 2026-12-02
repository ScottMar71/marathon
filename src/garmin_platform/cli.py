"""Command line for migrate, status, backfill, and sync."""

from __future__ import annotations

import argparse
import sys
from datetime import date, timedelta
from pathlib import Path

from garmin_personal_api import HttpError

from garmin_platform.client import ActivityFetchError, PersonalApi
from garmin_platform.config import ConfigError, load_settings
from garmin_platform.db import connect_db
from garmin_platform.migrate import apply_migrations
from garmin_platform.normalize import find_timezone
from garmin_platform.sync import inclusive_days, run_sync


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="garmin-platform")
    parser.add_argument("--root", type=Path, default=Path.cwd())
    sub = parser.add_subparsers(dest="command", required=True)

    sub.add_parser("migrate", help="Apply SQL migrations")

    sub.add_parser("status", help="Check the token, timezone, and database")

    backfill = sub.add_parser("backfill", help="Load history, skipping windows already stored")
    backfill.add_argument("--start", type=date.fromisoformat)
    backfill.add_argument("--end", type=date.fromisoformat)

    sync = sub.add_parser("sync", help="Re-read the last 21 days")
    sync.add_argument("--end", type=date.fromisoformat)

    args = parser.parse_args(argv)
    try:
        settings = load_settings(args.root)
    except ConfigError as exc:
        print(exc, file=sys.stderr)
        return 2

    try:
        if args.command == "migrate":
            return _migrate(settings)
        if args.command == "status":
            return _status(settings)
        if args.command == "backfill":
            start = args.start or settings.backfill_start
            end = args.end or date.today()
            return _run(settings, "backfill", start, end)
        end = args.end or date.today()
        return _run(settings, "sync", inclusive_days(end, 21), end)
    except ConfigError as exc:
        print(exc, file=sys.stderr)
        return 2
    except (HttpError, ActivityFetchError) as exc:
        print(f"Garmin returned HTTP {exc.status_code}", file=sys.stderr)
        return 1


def _migrate(settings) -> int:
    migrations = settings.project_root / "db" / "migrations"
    with connect_db(settings) as conn:
        applied = apply_migrations(conn, migrations)
    if applied:
        print("applied " + ", ".join(applied))
    else:
        print("migrations already applied")
    return 0


def _status(settings) -> int:
    with PersonalApi(settings) as api:
        expires = api.token_expires_at().strftime("%Y-%m-%dT%H:%M:%SZ")
        timezone = find_timezone(api.profile()) or "unknown"
    print(f"token_expires_at: {expires}")
    print(f"account_timezone: {timezone}")
    if settings.key_expires_on is None:
        print("key_expires_on: not set")
    else:
        remaining = (settings.key_expires_on - date.today()).days
        suffix = " (renew soon)" if remaining <= 14 else ""
        print(f"key_expires_on: {settings.key_expires_on.isoformat()}{suffix}")
    with connect_db(settings) as conn:
        with conn.cursor() as cur:
            cur.execute("SELECT 1")
            cur.fetchone()
    print("database: ok")
    return 0


def _run(settings, mode: str, start: date, end: date) -> int:
    if end < start:
        print("end date is before start date", file=sys.stderr)
        return 2
    _migrate(settings)
    with PersonalApi(settings) as api, connect_db(settings) as conn:
        stats = run_sync(settings, api, conn, mode=mode, start=start, end=end)
    print(
        "{mode} {start}..{end} windows_ok={ok} windows_empty={empty} "
        "windows_failed={failed} activities={activities} fits={fits}".format(
            mode=mode,
            start=start.isoformat(),
            end=end.isoformat(),
            ok=stats["windows_success"],
            empty=stats["windows_empty"],
            failed=stats["windows_failed"],
            activities=stats["activities_seen"],
            fits=stats["fits_parsed"],
        )
    )
    return 1 if stats["windows_failed"] or stats.get("run_error") else 0


if __name__ == "__main__":
    raise SystemExit(main())
