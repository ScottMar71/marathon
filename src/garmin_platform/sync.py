"""Windowed ingest into Postgres. Search, detail, workouts, and FIT files."""

from __future__ import annotations

from datetime import date, timedelta
from typing import Any, Protocol

from psycopg import Connection
from psycopg.types.json import Json

from garmin_platform.client import ActivityFetchError
from garmin_platform.config import Settings
from garmin_platform.fit_parse import kilometre_splits, read_zip
from garmin_platform.hashing import bytes_sha256, payload_sha256
from garmin_platform.normalize import activity_id, activity_row, find_timezone, structured_workout
from garmin_platform.raw_store import write_fit_zip, write_json
from garmin_platform.windows import (
    SearchFailure,
    WindowResult,
    collect_windows,
    iter_windows,
    uncovered_ranges,
)


class ActivitySource(Protocol):
    def profile(self) -> dict[str, Any]: ...

    def search_page(self, start: date, end: date, offset: int, limit: int) -> list[dict[str, Any]]: ...

    def activity(self, activity_id: int) -> dict[str, Any]: ...

    def workouts(self, activity_id: int) -> Any: ...

    def download(self, activity_id: int) -> bytes: ...


def run_sync(
    settings: Settings,
    source: ActivitySource,
    conn: Connection,
    *,
    mode: str,
    start: date,
    end: date,
) -> dict[str, int]:
    """Backfill or incremental sync. Each window commits on its own."""
    stats = {
        "windows_success": 0,
        "windows_empty": 0,
        "windows_failed": 0,
        "activities_seen": 0,
        "details_fetched": 0,
        "fits_downloaded": 0,
        "fits_parsed": 0,
        "activity_errors": 0,
    }
    run_id = _start_run(conn, mode)
    error: str | None = None
    try:
        _store_timezone(conn, source.profile())
        conn.commit()
        ranges = _ranges_to_fetch(conn, mode, start, end)
        for window_start, window_end in ranges:
            results = collect_windows(source.search_page, window_start, window_end)
            for result in results:
                _persist_window(settings, source, conn, result, stats)
    except Exception as exc:
        conn.rollback()
        error = type(exc).__name__
        stats["run_error"] = 1
    finally:
        _finish_run(conn, run_id, "failed" if error else "success", stats, error)
        conn.commit()
    return stats


def mark_missing(conn: Connection, start: date, end: date, seen_ids: list[int]) -> None:
    """Mark activities inside a successful window that Connect no longer returns."""
    with conn.cursor() as cur:
        cur.execute(
            """
            UPDATE activities
            SET missing_from_connect = true, updated_at = now()
            WHERE missing_from_connect = false
              AND start_time_local::date BETWEEN %s AND %s
              AND NOT (activity_id = ANY(%s))
            """,
            (start, end, seen_ids),
        )


def _ranges_to_fetch(conn: Connection, mode: str, start: date, end: date) -> list[tuple[date, date]]:
    planned = iter_windows(start, end, 28)
    if mode != "backfill":
        return planned
    covered = _covered_ranges(conn, start, end)
    ranges: list[tuple[date, date]] = []
    for window_start, window_end in planned:
        ranges.extend(uncovered_ranges(window_start, window_end, covered))
    return ranges


def _persist_window(
    settings: Settings,
    source: ActivitySource,
    conn: Connection,
    result: WindowResult,
    stats: dict[str, int],
) -> None:
    if result.status == "failed":
        _save_window(conn, result)
        conn.commit()
        stats["windows_failed"] += 1
        return
    seen: list[int] = []
    try:
        _store_raw(
            conn,
            settings,
            "search",
            result.activities,
            activity=None,
            window_start=result.start,
            window_end=result.end,
        )
        for payload in result.activities:
            identifier = activity_id(payload)
            if identifier is None:
                continue
            seen.append(identifier)
            stats["activities_seen"] += 1
            _ingest_activity(settings, source, conn, identifier, payload, stats)
        mark_missing(conn, result.start, result.end, seen)
        _save_window(conn, result)
        conn.commit()
    except Exception as exc:
        conn.rollback()
        failed = WindowResult(
            result.start,
            result.end,
            status="failed",
            error=type(exc).__name__,
        )
        _save_window(conn, failed)
        conn.commit()
        stats["windows_failed"] += 1
        return
    if result.status == "empty":
        stats["windows_empty"] += 1
    else:
        stats["windows_success"] += 1


def _ingest_activity(
    settings: Settings,
    source: ActivitySource,
    conn: Connection,
    identifier: int,
    search_payload: dict[str, Any],
    stats: dict[str, int],
) -> None:
    search_sha = payload_sha256(search_payload)
    stored = _load_activity(conn, identifier)
    detail = None
    detail_sha = stored["detail_sha256"] if stored else None
    if stored is None or stored["search_sha256"] != search_sha or stored["detail_sha256"] is None:
        try:
            detail = source.activity(identifier)
        except (ActivityFetchError, SearchFailure):
            stats["activity_errors"] += 1
            detail = None
            detail_sha = None
        else:
            detail_sha = payload_sha256(detail)
            _store_raw(conn, settings, "detail", detail, identifier, None, None)
            stats["details_fetched"] += 1
    row = activity_row(search_payload, detail)
    row["activity_id"] = identifier
    row["search_sha256"] = search_sha
    row["detail_sha256"] = detail_sha
    workouts_sha = stored["workouts_sha256"] if stored else None
    detail_changed = stored is None or stored["detail_sha256"] != detail_sha
    if detail_sha is not None and (workouts_sha is None or detail_changed):
        try:
            workout_payload = source.workouts(identifier)
        except (ActivityFetchError, SearchFailure):
            stats["activity_errors"] += 1
        else:
            workouts_sha = payload_sha256(workout_payload)
            _store_raw(conn, settings, "workouts", workout_payload, identifier, None, None)
            _save_workout(conn, identifier, workout_payload, workouts_sha)
    fit_sha = stored["fit_sha256"] if stored else None
    if detail_sha is not None and (fit_sha is None or detail_changed):
        try:
            blob = source.download(identifier)
        except (ActivityFetchError, SearchFailure):
            stats["activity_errors"] += 1
        else:
            fit_sha = bytes_sha256(blob)
            path = write_fit_zip(settings.data_dir, identifier, fit_sha, blob)
            relative = path.relative_to(settings.data_dir).as_posix()
            _save_fit_file(conn, identifier, fit_sha, len(blob), relative)
            stats["fits_downloaded"] += 1
    if fit_sha and _fit_needs_parse(conn, identifier, fit_sha):
        _parse_fit(conn, settings, identifier, fit_sha)
        stats["fits_parsed"] += 1
    _save_activity(conn, row, workouts_sha, fit_sha)


def _parse_fit(conn: Connection, settings: Settings, identifier: int, fit_sha: str) -> None:
    path = settings.data_dir / "raw" / "fit" / str(identifier) / f"{fit_sha}.zip"
    try:
        laps, samples = read_zip(path.read_bytes())
        splits = kilometre_splits(samples)
    except Exception as exc:
        _mark_fit_parsed(conn, identifier, fit_sha, error=type(exc).__name__)
        return
    with conn.cursor() as cur:
        cur.execute("DELETE FROM laps WHERE activity_id = %s", (identifier,))
        cur.execute("DELETE FROM samples WHERE activity_id = %s", (identifier,))
        cur.execute("DELETE FROM km_splits WHERE activity_id = %s", (identifier,))
        if laps:
            cur.executemany(
                """
                INSERT INTO laps (
                    activity_id, lap_index, start_time, elapsed_s, moving_s, distance_m,
                    avg_hr, max_hr, avg_speed_mps, avg_cadence, avg_power, total_ascent_m
                )
                VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s)
                """,
                [(identifier, * _lap_tuple(lap)) for lap in laps],
            )
        if samples:
            cur.executemany(
                """
                INSERT INTO samples (
                    activity_id, sample_index, elapsed_s, distance_m, speed_mps, altitude_m,
                    heart_rate, cadence, power, latitude, longitude, temperature_c
                )
                VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s)
                """,
                [(identifier, *_sample_tuple(sample)) for sample in samples],
            )
        if splits:
            cur.executemany(
                """
                INSERT INTO km_splits (
                    activity_id, split_index, distance_m, duration_s, avg_hr, avg_cadence, elevation_gain_m
                )
                VALUES (%s, %s, %s, %s, %s, %s, %s)
                """,
                [
                    (
                        identifier,
                        split["split_index"],
                        split["distance_m"],
                        split["duration_s"],
                        split["avg_hr"],
                        split["avg_cadence"],
                        split["elevation_gain_m"],
                    )
                    for split in splits
                ],
            )
    _mark_fit_parsed(conn, identifier, fit_sha, error=None)


def _store_timezone(conn: Connection, profile: dict[str, Any]) -> None:
    timezone = find_timezone(profile)
    if not timezone:
        return
    with conn.cursor() as cur:
        cur.execute(
            """
            INSERT INTO account_settings (id, timezone)
            VALUES (true, %s)
            ON CONFLICT (id) DO UPDATE SET timezone = EXCLUDED.timezone, updated_at = now()
            """,
            (timezone,),
        )


def _store_raw(
    conn: Connection,
    settings: Settings,
    resource: str,
    payload: Any,
    activity: int | None,
    window_start: date | None,
    window_end: date | None,
) -> None:
    sha = payload_sha256(payload)
    write_json(settings.data_dir, resource, sha, payload)
    with conn.cursor() as cur:
        cur.execute(
            """
            INSERT INTO raw_documents (
                resource, activity_id, window_start, window_end, http_status, sha256, body
            )
            SELECT %s, %s, %s, %s, 200, %s, %s
            WHERE NOT EXISTS (
                SELECT 1 FROM raw_documents
                WHERE resource = %s
                  AND sha256 = %s
                  AND COALESCE(activity_id, 0) = COALESCE(%s, 0)
                  AND COALESCE(window_start, DATE '1970-01-01') = COALESCE(%s, DATE '1970-01-01')
                  AND COALESCE(window_end, DATE '1970-01-01') = COALESCE(%s, DATE '1970-01-01')
            )
            """,
            (
                resource,
                activity,
                window_start,
                window_end,
                sha,
                Json(payload),
                resource,
                sha,
                activity,
                window_start,
                window_end,
            ),
        )


def _save_activity(conn: Connection, row: dict[str, Any], workouts_sha: str | None, fit_sha: str | None) -> None:
    with conn.cursor() as cur:
        cur.execute(
            """
            INSERT INTO activities (
                activity_id, activity_name, activity_type_key, activity_subtype_key,
                start_time_local, start_time_gmt, distance_m, duration_s, moving_duration_s,
                elevation_gain_m, elevation_loss_m, calories, avg_hr, max_hr, avg_speed_mps,
                max_speed_mps, avg_cadence, avg_power, device_name, search_sha256, detail_sha256,
                workouts_sha256, fit_sha256, missing_from_connect, updated_at
            )
            VALUES (
                %(activity_id)s, %(activity_name)s, %(activity_type_key)s, %(activity_subtype_key)s,
                %(start_time_local)s, %(start_time_gmt)s, %(distance_m)s, %(duration_s)s,
                %(moving_duration_s)s, %(elevation_gain_m)s, %(elevation_loss_m)s, %(calories)s,
                %(avg_hr)s, %(max_hr)s, %(avg_speed_mps)s, %(max_speed_mps)s, %(avg_cadence)s,
                %(avg_power)s, %(device_name)s, %(search_sha256)s, %(detail_sha256)s,
                %(workouts_sha256)s, %(fit_sha256)s, false, now()
            )
            ON CONFLICT (activity_id) DO UPDATE SET
                activity_name = EXCLUDED.activity_name,
                activity_type_key = EXCLUDED.activity_type_key,
                activity_subtype_key = EXCLUDED.activity_subtype_key,
                start_time_local = EXCLUDED.start_time_local,
                start_time_gmt = EXCLUDED.start_time_gmt,
                distance_m = EXCLUDED.distance_m,
                duration_s = EXCLUDED.duration_s,
                moving_duration_s = EXCLUDED.moving_duration_s,
                elevation_gain_m = EXCLUDED.elevation_gain_m,
                elevation_loss_m = EXCLUDED.elevation_loss_m,
                calories = EXCLUDED.calories,
                avg_hr = EXCLUDED.avg_hr,
                max_hr = EXCLUDED.max_hr,
                avg_speed_mps = EXCLUDED.avg_speed_mps,
                max_speed_mps = EXCLUDED.max_speed_mps,
                avg_cadence = EXCLUDED.avg_cadence,
                avg_power = EXCLUDED.avg_power,
                device_name = COALESCE(EXCLUDED.device_name, activities.device_name),
                search_sha256 = EXCLUDED.search_sha256,
                detail_sha256 = COALESCE(EXCLUDED.detail_sha256, activities.detail_sha256),
                workouts_sha256 = COALESCE(EXCLUDED.workouts_sha256, activities.workouts_sha256),
                fit_sha256 = COALESCE(EXCLUDED.fit_sha256, activities.fit_sha256),
                missing_from_connect = false,
                updated_at = now()
            """,
            {**row, "workouts_sha256": workouts_sha, "fit_sha256": fit_sha},
        )


def _save_workout(conn: Connection, identifier: int, payload: Any, sha: str) -> None:
    workout = structured_workout(payload)
    with conn.cursor() as cur:
        if workout is None:
            cur.execute("DELETE FROM workouts WHERE activity_id = %s", (identifier,))
            return
        cur.execute(
            """
            INSERT INTO workouts (activity_id, workout_name, manufacturer, sport, steps, sha256)
            VALUES (%s, %s, %s, %s, %s, %s)
            ON CONFLICT (activity_id) DO UPDATE SET
                workout_name = EXCLUDED.workout_name,
                manufacturer = EXCLUDED.manufacturer,
                sport = EXCLUDED.sport,
                steps = EXCLUDED.steps,
                sha256 = EXCLUDED.sha256
            """,
            (
                identifier,
                workout["workout_name"],
                workout["manufacturer"],
                workout["sport"],
                Json(workout["steps"]),
                sha,
            ),
        )


def _save_fit_file(conn: Connection, identifier: int, sha: str, size: int, relative: str) -> None:
    with conn.cursor() as cur:
        cur.execute(
            """
            INSERT INTO fit_files (activity_id, sha256, byte_size, relative_path)
            VALUES (%s, %s, %s, %s)
            ON CONFLICT (activity_id, sha256) DO NOTHING
            """,
            (identifier, sha, size, relative),
        )


def _fit_needs_parse(conn: Connection, identifier: int, sha: str) -> bool:
    with conn.cursor() as cur:
        cur.execute(
            """
            SELECT parsed_at FROM fit_files
            WHERE activity_id = %s AND sha256 = %s
            """,
            (identifier, sha),
        )
        row = cur.fetchone()
    return row is None or row[0] is None


def _mark_fit_parsed(conn: Connection, identifier: int, sha: str, error: str | None) -> None:
    with conn.cursor() as cur:
        cur.execute(
            """
            UPDATE fit_files
            SET parsed_at = now(), parse_error = %s
            WHERE activity_id = %s AND sha256 = %s
            """,
            (error, identifier, sha),
        )


def _load_activity(conn: Connection, identifier: int) -> dict[str, Any] | None:
    with conn.cursor() as cur:
        cur.execute(
            """
            SELECT search_sha256, detail_sha256, workouts_sha256, fit_sha256
            FROM activities WHERE activity_id = %s
            """,
            (identifier,),
        )
        row = cur.fetchone()
    if row is None:
        return None
    return {
        "search_sha256": row[0],
        "detail_sha256": row[1],
        "workouts_sha256": row[2],
        "fit_sha256": row[3],
    }


def _save_window(conn: Connection, result: WindowResult) -> None:
    with conn.cursor() as cur:
        cur.execute(
            """
            INSERT INTO sync_windows (
                window_start, window_end, status, activity_count, attempts, last_error
            )
            VALUES (%s, %s, %s, %s, 1, %s)
            ON CONFLICT (window_start, window_end) DO UPDATE SET
                status = EXCLUDED.status,
                activity_count = EXCLUDED.activity_count,
                attempts = sync_windows.attempts + 1,
                last_error = EXCLUDED.last_error,
                completed_at = now()
            """,
            (
                result.start,
                result.end,
                result.status,
                len(result.activities),
                result.error,
            ),
        )


def _covered_ranges(conn: Connection, start: date, end: date) -> list[tuple[date, date]]:
    with conn.cursor() as cur:
        cur.execute(
            """
            SELECT window_start, window_end
            FROM sync_windows
            WHERE status IN ('success', 'empty')
              AND window_end >= %s
              AND window_start <= %s
            """,
            (start, end),
        )
        return [(row[0], row[1]) for row in cur.fetchall()]


def _start_run(conn: Connection, mode: str) -> int:
    with conn.cursor() as cur:
        cur.execute(
            "INSERT INTO sync_runs (mode, status) VALUES (%s, 'running') RETURNING id",
            (mode,),
        )
        run_id = cur.fetchone()[0]
    conn.commit()
    return run_id


def _finish_run(conn: Connection, run_id: int, status: str, stats: dict[str, int], error: str | None) -> None:
    with conn.cursor() as cur:
        cur.execute(
            """
            UPDATE sync_runs
            SET finished_at = now(), status = %s, stats = %s, last_error = %s
            WHERE id = %s
            """,
            (status, Json(stats), error, run_id),
        )


def _lap_tuple(lap: dict[str, Any]) -> tuple[Any, ...]:
    return (
        lap["lap_index"],
        lap["start_time"],
        lap["elapsed_s"],
        lap["moving_s"],
        lap["distance_m"],
        lap["avg_hr"],
        lap["max_hr"],
        lap["avg_speed_mps"],
        lap["avg_cadence"],
        lap["avg_power"],
        lap["total_ascent_m"],
    )


def _sample_tuple(sample: dict[str, Any]) -> tuple[Any, ...]:
    return (
        sample["sample_index"],
        sample["elapsed_s"],
        sample["distance_m"],
        sample["speed_mps"],
        sample["altitude_m"],
        sample["heart_rate"],
        sample["cadence"],
        sample["power"],
        sample["latitude"],
        sample["longitude"],
        sample["temperature_c"],
    )


def inclusive_days(end: date, days: int) -> date:
    return end - timedelta(days=days - 1)
