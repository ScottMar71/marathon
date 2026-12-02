from garmin_platform.normalize import activity_row, find_timezone, parse_local, structured_workout


def test_activity_row_reads_summary_and_top_level_fields():
    search = {
        "activityId": 42,
        "activityName": "Easy",
        "activityType": {"typeKey": "running"},
        "startTimeLocal": "2026-12-01 07:30:00",
        "distance": 10000,
        "duration": 3600,
        "averageHR": 140,
    }
    detail = {"summaryDTO": {"elevationGain": 80, "averageSpeed": 2.8}, "deviceName": "Forerunner"}
    row = activity_row(search, detail)
    assert row["activity_id"] == 42
    assert row["activity_type_key"] == "running"
    assert row["start_time_local"] == parse_local("2026-12-01 07:30:00")
    assert row["distance_m"] == 10000
    assert row["elevation_gain_m"] == 80
    assert row["device_name"] == "Forerunner"
    assert row["avg_hr"] == 140


def test_local_time_accepts_both_garmin_formats():
    assert parse_local("2026-10-22 04:50:01") is not None
    assert parse_local("2026-10-21T11:31:20.0") is not None


def test_placeholder_workout_is_ignored_and_active_steps_are_kept():
    payload = [
        {"workoutName": "", "manufacturer": "", "sport": "GENERIC", "workoutSteps": []},
        {
            "workoutName": "Tempo",
            "manufacturer": "GARMIN",
            "sport": "RUNNING",
            "workoutSteps": [{"intensity": "ACTIVE", "durationValue": 480}],
        },
    ]
    workout = structured_workout(payload)
    assert workout is not None
    assert workout["workout_name"] == "Tempo"
    assert workout["steps"][0]["intensity"] == "ACTIVE"
    assert structured_workout([payload[0]]) is None


def test_timezone_is_found_without_returning_other_profile_fields():
    assert find_timezone({"displayName": "Runner", "timeZone": "Europe/London"}) == "Europe/London"
