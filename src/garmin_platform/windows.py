"""Date windows and the search bisect used when Garmin returns HTTP 500."""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass, field
from datetime import date, timedelta
from typing import Any


class SearchFailure(Exception):
    """A search page failed with an HTTP status worth recording."""

    def __init__(self, status_code: int) -> None:
        self.status_code = status_code
        super().__init__(f"HTTP {status_code}")


SearchPage = Callable[[date, date, int, int], list[dict[str, Any]]]


@dataclass
class WindowResult:
    start: date
    end: date
    activities: list[dict[str, Any]] = field(default_factory=list)
    status: str = "success"
    error: str | None = None


def iter_windows(start: date, end: date, days: int = 28) -> list[tuple[date, date]]:
    """Inclusive windows of at most `days` calendar days."""
    if days < 1:
        raise ValueError("days must be positive")
    if end < start:
        return []
    windows: list[tuple[date, date]] = []
    cursor = start
    while cursor <= end:
        window_end = min(cursor + timedelta(days=days - 1), end)
        windows.append((cursor, window_end))
        cursor = window_end + timedelta(days=1)
    return windows


def uncovered_ranges(
    start: date,
    end: date,
    covered: list[tuple[date, date]],
) -> list[tuple[date, date]]:
    """Return inclusive sub-ranges of start..end that no covered range contains."""
    ranges: list[tuple[date, date]] = []
    run_start: date | None = None
    run_end: date | None = None
    day = start
    while day <= end:
        if _covered(day, covered):
            if run_start is not None and run_end is not None:
                ranges.append((run_start, run_end))
                run_start = None
                run_end = None
        elif run_start is None:
            run_start = day
            run_end = day
        else:
            run_end = day
        day += timedelta(days=1)
    if run_start is not None and run_end is not None:
        ranges.append((run_start, run_end))
    return ranges


def collect_windows(search_page: SearchPage, start: date, end: date, limit: int = 20) -> list[WindowResult]:
    """Fetch one window, splitting it in half after HTTP 500 until a single day."""
    try:
        activities = _all_pages(search_page, start, end, limit)
    except SearchFailure as exc:
        if exc.status_code >= 500 and start < end:
            midpoint = start + (end - start) // 2
            right = midpoint + timedelta(days=1)
            if right > end:
                return [WindowResult(start, end, status="failed", error=str(exc))]
            return collect_windows(search_page, start, midpoint, limit) + collect_windows(
                search_page, right, end, limit
            )
        return [WindowResult(start, end, status="failed", error=str(exc))]
    status = "empty" if not activities else "success"
    return [WindowResult(start, end, activities, status)]


def _all_pages(search_page: SearchPage, start: date, end: date, limit: int) -> list[dict[str, Any]]:
    offset = 0
    rows: list[dict[str, Any]] = []
    while True:
        page = search_page(start, end, offset, limit)
        if not page:
            return rows
        rows.extend(page)
        if len(page) < limit:
            return rows
        offset += len(page)


def _covered(day: date, covered: list[tuple[date, date]]) -> bool:
    return any(start <= day <= end for start, end in covered)
