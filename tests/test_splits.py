from datetime import datetime

from garmin_platform.fit_parse import kilometre_splits, laps_from_messages, samples_from_messages


def test_samples_and_laps_map_fit_messages():
    origin = datetime(2026, 12, 1, 7, 30, 0)
    messages = {
        "record_mesgs": [
            {
                "timestamp": origin,
                "distance": 0,
                "enhanced_speed": 3,
                "enhanced_altitude": 10,
                "heart_rate": 130,
                "cadence": 170,
                "position_lat": int(51.5 / (180 / 2**31)),
                "position_long": int(0.1 / (180 / 2**31)),
            },
            {
                "timestamp": datetime(2026, 12, 1, 7, 35, 0),
                "distance": 1000,
                "heart_rate": 150,
                "altitude": 20,
            },
        ],
        "lap_mesgs": [
            {
                "start_time": origin,
                "total_elapsed_time": 300,
                "total_timer_time": 290,
                "total_distance": 1000,
                "avg_heart_rate": 140,
                "enhanced_avg_speed": 3.3,
                "total_ascent": 10,
            }
        ],
    }
    samples = samples_from_messages(messages)
    laps = laps_from_messages(messages)
    assert samples[1]["elapsed_s"] == 300
    assert samples[1]["distance_m"] == 1000
    assert samples[0]["latitude"] == pytest_approx(51.5)
    assert laps[0]["distance_m"] == 1000
    assert laps[0]["avg_speed_mps"] == 3.3


def test_kilometre_splits_use_elapsed_distance_and_climb():
    samples = [
        {"elapsed_s": 0, "distance_m": 0, "altitude_m": 0, "heart_rate": 120, "cadence": 160},
        {"elapsed_s": 300, "distance_m": 1000, "altitude_m": 10, "heart_rate": 140, "cadence": 170},
        {"elapsed_s": 600, "distance_m": 2000, "altitude_m": 8, "heart_rate": 150, "cadence": 172},
    ]
    splits = kilometre_splits(samples)
    assert len(splits) == 2
    assert splits[0]["duration_s"] == 300
    assert splits[0]["elevation_gain_m"] == 10
    assert splits[0]["avg_hr"] == 140
    assert splits[1]["elevation_gain_m"] == 0
    assert splits[1]["distance_m"] == 1000


def test_samples_without_distance_do_not_become_splits():
    assert kilometre_splits([{"elapsed_s": 1, "distance_m": None}]) == []


def pytest_approx(value: float):
    class _Approx:
        def __eq__(self, other: object) -> bool:
            return isinstance(other, (int, float)) and abs(other - value) < 0.0001

    return _Approx()
