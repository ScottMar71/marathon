from datetime import date

import pytest

from garmin_platform.windows import SearchFailure, collect_windows, iter_windows, uncovered_ranges


def test_windows_are_inclusive_and_capped_at_28_days():
    windows = iter_windows(date(2026, 1, 1), date(2026, 2, 15), 28)
    assert windows[0] == (date(2026, 1, 1), date(2026, 1, 28))
    assert windows[1] == (date(2026, 1, 29), date(2026, 2, 15))
    assert windows[-1][1] == date(2026, 2, 15)


def test_uncovered_ranges_skip_completed_days():
    ranges = uncovered_ranges(
        date(2026, 1, 1),
        date(2026, 1, 5),
        [(date(2026, 1, 2), date(2026, 1, 3))],
    )
    assert ranges == [
        (date(2026, 1, 1), date(2026, 1, 1)),
        (date(2026, 1, 4), date(2026, 1, 5)),
    ]


def test_short_page_stops_pagination():
    def search(_start, _end, offset, limit):
        rows = [{"activityId": index} for index in range(25)]
        return rows[offset : offset + limit]

    result = collect_windows(search, date(2026, 1, 1), date(2026, 1, 2), limit=20)
    assert result[0].status == "success"
    assert len(result[0].activities) == 25


def test_empty_page_is_an_empty_window():
    result = collect_windows(lambda *_args: [], date(2026, 1, 1), date(2026, 1, 7))
    assert result[0].status == "empty"
    assert result[0].activities == []


def test_http_500_bisects_until_the_days_succeed():
    def search(start, end, _offset, _limit):
        if (end - start).days > 0:
            raise SearchFailure(500)
        return [{"activityId": start.toordinal()}]

    result = collect_windows(search, date(2026, 1, 1), date(2026, 1, 3), limit=20)
    assert [item.status for item in result] == ["success", "success", "success"]
    assert sum(len(item.activities) for item in result) == 3


def test_http_500_on_one_day_stays_failed():
    def search(*_args):
        raise SearchFailure(500)

    result = collect_windows(search, date(2026, 1, 1), date(2026, 1, 1))
    assert result[0].status == "failed"
    assert result[0].error == "HTTP 500"


def test_days_must_be_positive():
    with pytest.raises(ValueError):
        iter_windows(date(2026, 1, 1), date(2026, 1, 2), 0)
