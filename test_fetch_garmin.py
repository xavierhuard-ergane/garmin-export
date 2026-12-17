"""Offline tests: a fake client with invented values, no Garmin account needed."""

import json

import fetch_garmin as fg


class FakeClient:
    def __init__(self):
        self.calls = 0

    def _day(self, value):
        self.calls += 1
        return value

    def get_hrv_data(self, day):
        return self._day({"hrvSummary": {"lastNightAvg": 50}, "hrvReadings": [{"hrvValue": 50}]})

    def get_sleep_data(self, day):
        return self._day({"dailySleepDTO": {"calendarDate": day, "sleepTimeSeconds": None}})

    def get_stress_data(self, day):
        return self._day({"calendarDate": day, "avgStressLevel": 20})

    get_all_day_stress = get_stress_data

    def get_steps_data(self, day):
        raise RuntimeError("simulated failure")

    def get_activities_by_date(self, start, end, kind=None):
        return [{"activityId": 1, "activityType": {"typeKey": "running"}, "duration": 600}]

    def get_activity(self, aid):
        return {"activityId": aid}

    get_activity_details = get_activity_splits = get_activity_hr_in_timezones = get_activity

    def download_activity(self, aid, fmt):
        return b"PK"


def args(tmp_path, *extra):
    return fg.parse_args(["--start", "2024-01-01", "--end", "2024-01-02", "--delay", "0",
                          "--out", str(tmp_path), *extra])


def test_export_reports_each_outcome(tmp_path, monkeypatch):
    monkeypatch.setattr(fg.time, "sleep", lambda s: None)
    fg.run(FakeClient(), args(tmp_path, "--activity-files"))
    index = json.loads((tmp_path / "index.json").read_text())
    assert len(index) == 2
    assert index[0]["hrv"] == "exported"
    assert index[0]["sleep"] == "empty"
    assert index[0]["steps"] == "unavailable"
    assert (tmp_path / "activities/1/original.zip").read_bytes() == b"PK"
    assert (tmp_path / "activities/1/hr_zones.json").exists()


def test_resume_skips_existing_files(tmp_path, monkeypatch):
    monkeypatch.setattr(fg.time, "sleep", lambda s: None)
    fg.run(FakeClient(), args(tmp_path, "--datasets", "hrv"))
    again = FakeClient()
    fg.run(again, args(tmp_path, "--datasets", "hrv", "--resume"))
    assert again.calls == 0
