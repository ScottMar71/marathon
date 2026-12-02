import io
import zipfile
from datetime import date

import pytest

from garmin_platform.config import load_settings
from garmin_platform.db import connect_db
from garmin_platform.migrate import apply_migrations
from garmin_platform.sync import mark_missing, run_sync


pytestmark = pytest.mark.filterwarnings("ignore")


def test_migrations_are_idempotent_and_views_count_runs():
    settings = _settings()
    if settings is None:
        pytest.skip("Postgres is not available")
    migrations = settings.project_root / "db" / "migrations"
    with connect_db(settings) as conn:
        first = apply_migrations(conn, migrations)
        second = apply_migrations(conn, migrations)
        assert second == []
        assert "001_init.sql" in first or _applied(conn, "001_init.sql")
        assert _applied(conn, "002_views.sql")
        with conn.cursor() as cur:
            cur.execute(
                """
                INSERT INTO activities (
                    activity_id, activity_name, activity_type_key, start_time_local,
                    distance_m, duration_s, missing_from_connect
                )
                VALUES
                    (9001, 'Short', 'running', '2026-12-01 08:00:00', 5000, 1800, false),
                    (9002, 'Long', 'running', '2026-12-02 08:00:00', 18000, 7200, false),
                    (9003, 'Gone', 'running', '2026-12-02 09:00:00', 10000, 4000, true),
                    (9004, 'Ride', 'cycling', '2026-12-02 10:00:00', 40000, 5000, false)
                """
            )
            cur.execute(
                """
                SELECT run_count, distance_m
                FROM v_weekly_run_volume
                WHERE week_start = DATE '2026-11-30'
                """
            )
            count, distance = cur.fetchone()
            assert count == 2
            assert float(distance) == 23000
            cur.execute("SELECT activity_id FROM v_long_runs ORDER BY activity_id")
            assert [row[0] for row in cur.fetchall()] == [9002]
            mark_missing(conn, date(2026, 12, 2), date(2026, 12, 2), [9004])
            cur.execute(
                "SELECT missing_from_connect FROM activities WHERE activity_id = 9002"
            )
            assert cur.fetchone()[0] is True
        conn.rollback()


def test_sync_skips_placeholder_workouts_and_records_a_fit_error(tmp_path):
    settings = _settings()
    if settings is None:
        pytest.skip("Postgres is not available")
    settings.data_dir = tmp_path / "data"
    archive = io.BytesIO()
    with zipfile.ZipFile(archive, "w") as handle:
        handle.writestr("activity.txt", "not a fit file")
    blob = archive.getvalue()

    class FakeSource:
        def profile(self):
            return {"timeZone": "Europe/London"}

        def search_page(self, start, end, offset, limit):
            if offset > 0 or start != date(2026, 12, 1):
                return []
            return [
                {
                    "activityId": 42,
                    "activityName": "Easy",
                    "activityType": {"typeKey": "running"},
                    "startTimeLocal": "2026-12-01 07:30:00",
                    "distance": 5000,
                    "duration": 1800,
                    "averageHR": 140,
                }
            ]

        def activity(self, activity_id):
            assert activity_id == 42
            return {
                "activityId": 42,
                "summaryDTO": {"distance": 5000, "elevationGain": 40},
                "deviceName": "Forerunner",
            }

        def workouts(self, _activity_id):
            return [{"workoutName": "", "sport": "GENERIC", "workoutSteps": []}]

        def download(self, _activity_id):
            return blob

    migrations = settings.project_root / "db" / "migrations"
    with connect_db(settings) as conn:
        apply_migrations(conn, migrations)
        stats = run_sync(
            settings,
            FakeSource(),
            conn,
            mode="sync",
            start=date(2026, 12, 1),
            end=date(2026, 12, 1),
        )
        try:
            assert stats["windows_success"] == 1
            assert stats["details_fetched"] == 1
            assert stats["fits_downloaded"] == 1
            with conn.cursor() as cur:
                cur.execute(
                    """
                    SELECT distance_m, device_name, avg_hr
                    FROM activities WHERE activity_id = 42
                    """
                )
                distance, device, heart_rate = cur.fetchone()
                assert float(distance) == 5000
                assert device == "Forerunner"
                assert heart_rate == 140
                cur.execute("SELECT count(*) FROM workouts WHERE activity_id = 42")
                assert cur.fetchone()[0] == 0
                cur.execute("SELECT parse_error FROM fit_files WHERE activity_id = 42")
                assert cur.fetchone()[0]
        finally:
            statements = [
                "DELETE FROM samples WHERE activity_id = 42",
                "DELETE FROM laps WHERE activity_id = 42",
                "DELETE FROM km_splits WHERE activity_id = 42",
                "DELETE FROM fit_files WHERE activity_id = 42",
                "DELETE FROM workouts WHERE activity_id = 42",
                """
                DELETE FROM raw_documents WHERE activity_id = 42
                   OR (resource = 'search' AND window_start = DATE '2026-12-01')
                """,
                "DELETE FROM activities WHERE activity_id = 42",
                """
                DELETE FROM sync_windows
                WHERE window_start = DATE '2026-12-01' AND window_end = DATE '2026-12-01'
                """,
            ]
            with conn.cursor() as cur:
                for statement in statements:
                    cur.execute(statement)
            conn.commit()


def _settings():
    try:
        settings = load_settings()
        with connect_db(settings) as conn:
            with conn.cursor() as cur:
                cur.execute("SELECT 1")
        return settings
    except Exception:
        return None


def _applied(conn, version: str) -> bool:
    with conn.cursor() as cur:
        cur.execute("SELECT 1 FROM schema_migrations WHERE version = %s", (version,))
        return cur.fetchone() is not None
