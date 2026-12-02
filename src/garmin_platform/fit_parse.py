"""Parse FIT activity files into laps, samples, and kilometre splits."""

from __future__ import annotations

import io
import zipfile
from datetime import datetime
from typing import Any

_SEMICIRCLE = 180 / 2**31


def read_zip(blob: bytes) -> tuple[list[dict[str, Any]], list[dict[str, Any]]]:
    """Return laps and samples from an activity ZIP that contains one FIT file."""
    payload = _fit_member(blob)
    messages = decode_fit(payload)
    return laps_from_messages(messages), samples_from_messages(messages)


def decode_fit(payload: bytes) -> dict[str, Any]:
    from garmin_fit_sdk import Decoder, Stream

    stream = Stream.from_byte_array(payload)
    messages, _errors = Decoder(stream).read()
    if not isinstance(messages, dict):
        return {}
    return messages


def laps_from_messages(messages: dict[str, Any]) -> list[dict[str, Any]]:
    laps = []
    for index, lap in enumerate(messages.get("lap_mesgs") or []):
        if not isinstance(lap, dict):
            continue
        start = lap.get("start_time")
        laps.append(
            {
                "lap_index": index,
                "start_time": start.replace(tzinfo=None) if isinstance(start, datetime) else None,
                "elapsed_s": _number(lap.get("total_elapsed_time")),
                "moving_s": _number(lap.get("total_timer_time")),
                "distance_m": _number(lap.get("total_distance")),
                "avg_hr": _integer(lap.get("avg_heart_rate")),
                "max_hr": _integer(lap.get("max_heart_rate")),
                "avg_speed_mps": _number(_prefer(lap, "enhanced_avg_speed", "avg_speed")),
                "avg_cadence": _number(lap.get("avg_cadence")),
                "avg_power": _number(lap.get("avg_power")),
                "total_ascent_m": _number(lap.get("total_ascent")),
            }
        )
    return laps


def samples_from_messages(messages: dict[str, Any]) -> list[dict[str, Any]]:
    origin: datetime | None = None
    samples = []
    for index, record in enumerate(messages.get("record_mesgs") or []):
        if not isinstance(record, dict):
            continue
        timestamp = record.get("timestamp")
        if origin is None and isinstance(timestamp, datetime):
            origin = timestamp
        elapsed = None
        if isinstance(timestamp, datetime) and origin is not None:
            elapsed = (timestamp - origin).total_seconds()
        samples.append(
            {
                "sample_index": index,
                "elapsed_s": elapsed,
                "distance_m": _number(record.get("distance")),
                "speed_mps": _number(_prefer(record, "enhanced_speed", "speed")),
                "altitude_m": _number(_prefer(record, "enhanced_altitude", "altitude")),
                "heart_rate": _integer(record.get("heart_rate")),
                "cadence": _number(record.get("cadence")),
                "power": _number(record.get("power")),
                "latitude": _coordinate(record.get("position_lat")),
                "longitude": _coordinate(record.get("position_long")),
                "temperature_c": _number(record.get("temperature")),
            }
        )
    return samples


def kilometre_splits(samples: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """Build full and final partial kilometre splits from samples that have distance."""
    points = [
        sample
        for sample in samples
        if sample.get("elapsed_s") is not None and sample.get("distance_m") is not None
    ]
    points.sort(key=lambda sample: (sample["distance_m"], sample["elapsed_s"]))
    if len(points) < 2 or points[-1]["distance_m"] <= 0:
        return []
    splits = []
    start_m = 0.0
    max_m = float(points[-1]["distance_m"])
    index = 1
    while start_m < max_m - 0.5:
        end_m = min(start_m + 1000, max_m)
        duration = _elapsed_at(points, end_m) - _elapsed_at(points, start_m)
        if duration < 0:
            break
        heart_rates = _values_between(points, "heart_rate", start_m, end_m)
        cadences = _values_between(points, "cadence", start_m, end_m)
        splits.append(
            {
                "split_index": index,
                "distance_m": end_m - start_m,
                "duration_s": duration,
                "avg_hr": sum(heart_rates) / len(heart_rates) if heart_rates else None,
                "avg_cadence": sum(cadences) / len(cadences) if cadences else None,
                "elevation_gain_m": _elevation_gain(points, start_m, end_m),
            }
        )
        start_m = end_m
        index += 1
    return splits


def _fit_member(blob: bytes) -> bytes:
    with zipfile.ZipFile(io.BytesIO(blob)) as archive:
        names = [name for name in archive.namelist() if name.lower().endswith(".fit")]
        if not names:
            raise ValueError("Activity ZIP does not contain a FIT file")
        return archive.read(names[0])


def _elapsed_at(points: list[dict[str, Any]], distance_m: float) -> float:
    if distance_m <= points[0]["distance_m"]:
        return float(points[0]["elapsed_s"])
    if distance_m >= points[-1]["distance_m"]:
        return float(points[-1]["elapsed_s"])
    for left, right in zip(points, points[1:]):
        span = right["distance_m"] - left["distance_m"]
        if span <= 0 or not (left["distance_m"] <= distance_m <= right["distance_m"]):
            continue
        fraction = (distance_m - left["distance_m"]) / span
        return float(left["elapsed_s"] + fraction * (right["elapsed_s"] - left["elapsed_s"]))
    return float(points[-1]["elapsed_s"])


def _values_between(points: list[dict[str, Any]], key: str, start_m: float, end_m: float) -> list[float]:
    return [
        float(point[key])
        for point in points
        if point.get(key) is not None and start_m < point["distance_m"] <= end_m
    ]


def _elevation_gain(points: list[dict[str, Any]], start_m: float, end_m: float) -> float | None:
    ranged = [
        point
        for point in points
        if point.get("altitude_m") is not None and start_m <= point["distance_m"] <= end_m
    ]
    if len(ranged) < 2:
        return 0 if ranged else None
    gain = 0.0
    for left, right in zip(ranged, ranged[1:]):
        delta = right["altitude_m"] - left["altitude_m"]
        if delta > 0:
            gain += delta
    return gain


def _prefer(record: dict[str, Any], *keys: str) -> Any:
    for key in keys:
        if record.get(key) is not None:
            return record[key]
    return None


def _coordinate(value: Any) -> float | None:
    number = _number(value)
    if number is None:
        return None
    if abs(number) > 180:
        return number * _SEMICIRCLE
    return number


def _number(value: Any) -> float | None:
    if value is None or isinstance(value, bool):
        return None
    try:
        return float(value)
    except (TypeError, ValueError):
        return None


def _integer(value: Any) -> int | None:
    number = _number(value)
    if number is None:
        return None
    return int(round(number))
