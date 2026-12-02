"""Map Garmin JSON into columns. Unknown shapes stay in the raw payload."""

from __future__ import annotations

from datetime import UTC, datetime
from typing import Any


def activity_id(payload: dict[str, Any]) -> int | None:
    value = first_value([payload], [("activityId",), ("activity_id",)])
    if value is None:
        return None
    try:
        parsed = int(value)
    except (TypeError, ValueError):
        return None
    if parsed <= 0:
        return None
    return parsed


def activity_row(search: dict[str, Any] | None, detail: dict[str, Any] | None) -> dict[str, Any]:
    sources = [item for item in (detail, search) if isinstance(item, dict)]
    identifier = None
    for source in (search, detail):
        if isinstance(source, dict):
            identifier = activity_id(source)
            if identifier:
                break
    return {
        "activity_id": identifier,
        "activity_name": _text(first_value(sources, [("activityName",), ("name",)])),
        "activity_type_key": _text(
            first_value(sources, [("activityType", "typeKey"), ("activityTypeKey",)])
        ),
        "activity_subtype_key": _text(
            first_value(sources, [("eventType", "typeKey"), ("activitySubtype", "typeKey")])
        ),
        "start_time_local": parse_local(first_value(sources, [("startTimeLocal",)])),
        "start_time_gmt": parse_gmt(first_value(sources, [("startTimeGMT",), ("startTimeGmt",)])),
        "distance_m": _number(first_value(sources, [("distance",), ("distanceInMeters",)])),
        "duration_s": _number(first_value(sources, [("duration",), ("durationInSeconds",)])),
        "moving_duration_s": _number(first_value(sources, [("movingDuration",)])),
        "elevation_gain_m": _number(first_value(sources, [("elevationGain",)])),
        "elevation_loss_m": _number(first_value(sources, [("elevationLoss",)])),
        "calories": _number(first_value(sources, [("calories",), ("bmrCalories",)])),
        "avg_hr": _int(first_value(sources, [("averageHR",), ("avgHr",)])),
        "max_hr": _int(first_value(sources, [("maxHR",), ("maxHr",)])),
        "avg_speed_mps": _number(first_value(sources, [("averageSpeed",), ("avgSpeed",)])),
        "max_speed_mps": _number(first_value(sources, [("maxSpeed",)])),
        "avg_cadence": _number(
            first_value(
                sources,
                [
                    ("averageRunningCadenceInStepsPerMinute",),
                    ("averageBikingCadenceInRevPerMinute",),
                    ("avgCadence",),
                ],
            )
        ),
        "avg_power": _number(first_value(sources, [("avgPower",), ("averagePower",)])),
        "device_name": _text(
            first_value(sources, [("deviceName",), ("metadataDTO", "deviceName")])
        ),
    }


def structured_workout(payload: Any) -> dict[str, Any] | None:
    """Return the first workout that has an active step. Placeholders are ignored."""
    items = _workout_list(payload)
    for item in items:
        steps = _steps(item)
        if any(str(step.get("intensity", "")).upper() == "ACTIVE" for step in steps):
            return {
                "workout_name": _text(item.get("workoutName")),
                "manufacturer": _text(item.get("manufacturer")),
                "sport": _text(item.get("sport") if isinstance(item.get("sport"), str) else _nested_key(item.get("sport"))),
                "steps": steps,
            }
    return None


def find_timezone(payload: Any) -> str | None:
    found = _find_timezone(payload, 0)
    return found[1] if found else None


def parse_local(value: Any) -> datetime | None:
    if not isinstance(value, str) or not value.strip():
        return None
    text = value.strip()
    for fmt in ("%Y-%m-%d %H:%M:%S", "%Y-%m-%dT%H:%M:%S.%f", "%Y-%m-%dT%H:%M:%S"):
        try:
            return datetime.strptime(text, fmt)
        except ValueError:
            continue
    return None


def parse_gmt(value: Any) -> datetime | None:
    local = parse_local(value)
    if local is None:
        return None
    return local.replace(tzinfo=UTC)


def first_value(sources: list[dict[str, Any]], paths: list[tuple[str, ...]]) -> Any:
    for source in sources:
        pools = [source]
        summary = source.get("summaryDTO")
        if isinstance(summary, dict):
            pools.append(summary)
        for pool in pools:
            for path in paths:
                value = _dig(pool, path)
                if value is not None and value != "":
                    return value
    return None


def _workout_list(payload: Any) -> list[dict[str, Any]]:
    if isinstance(payload, list):
        return [item for item in payload if isinstance(item, dict)]
    if isinstance(payload, dict):
        for key in ("workouts", "workoutList"):
            value = payload.get(key)
            if isinstance(value, list):
                return [item for item in value if isinstance(item, dict)]
        if "workoutName" in payload or "workoutSteps" in payload or "steps" in payload:
            return [payload]
    return []


def _steps(workout: dict[str, Any]) -> list[Any]:
    for key in ("workoutSteps", "steps", "workoutStepList"):
        value = workout.get(key)
        if isinstance(value, list):
            return value
    return []


def _nested_key(value: Any) -> str | None:
    if isinstance(value, dict):
        key = value.get("typeKey") or value.get("key")
        return str(key) if key else None
    return None


def _find_timezone(payload: Any, depth: int) -> tuple[str, str] | None:
    if depth > 6 or not isinstance(payload, dict):
        return None
    for key, value in payload.items():
        if isinstance(value, str) and "timezone" in key.lower():
            return key, value
        if isinstance(value, dict):
            found = _find_timezone(value, depth + 1)
            if found:
                return found
    return None


def _dig(payload: dict[str, Any], path: tuple[str, ...]) -> Any:
    current: Any = payload
    for key in path:
        if not isinstance(current, dict):
            return None
        current = current.get(key)
    return current


def _text(value: Any) -> str | None:
    if value is None:
        return None
    text = str(value).strip()
    return text or None


def _number(value: Any) -> float | None:
    if value is None or value == "":
        return None
    try:
        return float(value)
    except (TypeError, ValueError):
        return None


def _int(value: Any) -> int | None:
    number = _number(value)
    if number is None:
        return None
    return int(round(number))
