from pathlib import Path

from garmin_platform.config import ConfigError, load_settings, require_key_file
from garmin_platform.hashing import payload_sha256
from garmin_platform.raw_store import write_fit_zip, write_json


def test_missing_key_file_is_rejected(tmp_path: Path):
    missing = tmp_path / "missing-key"
    try:
        require_key_file(missing)
    except ConfigError as exc:
        assert "missing" in str(exc)
    else:
        raise AssertionError("expected ConfigError")


def test_settings_require_a_database_url(tmp_path: Path):
    try:
        load_settings(tmp_path)
    except ConfigError as exc:
        assert "DATABASE_URL" in str(exc)
    else:
        raise AssertionError("expected ConfigError")


def test_raw_json_and_zip_keep_the_first_bytes(tmp_path: Path):
    payload = {"activityId": 7}
    sha = payload_sha256(payload)
    first = write_json(tmp_path, "detail", sha, payload)
    first.write_text('{"kept": true}\n')
    write_json(tmp_path, "detail", sha, {"activityId": 8})
    assert first.read_text() == '{"kept": true}\n'
    zip_path = write_fit_zip(tmp_path, 7, "abc", b"zip-a")
    write_fit_zip(tmp_path, 7, "abc", b"zip-b")
    assert zip_path.read_bytes() == b"zip-a"
