#!/usr/bin/env python3
"""Export your own Garmin Connect data to plain JSON files, in batches.

Usage:
    cp .env.example .env          # then fill in GARMIN_EMAIL / GARMIN_PASSWORD
    pip install -r requirements.txt
    python fetch_garmin.py --start 2024-01-01 --end 2024-01-31

Credentials are read from the environment (.env file), never from the command line.
"""

from __future__ import annotations

import argparse
import json
import logging
import os
import sys
import time
from datetime import date, timedelta
from pathlib import Path

from dotenv import load_dotenv
from garminconnect import Garmin, GarminConnectTooManyRequestsError

log = logging.getLogger("garmin-export")

MAX_ATTEMPTS = 3
RATE_LIMIT_BASE_WAIT = 30.0  # seconds; doubles on each consecutive HTTP 429
RATE_LIMIT_MAX_WAIT = 600.0

ALL_DATASETS = ["hrv", "sleep", "stress", "steps", "activities"]

# Dataset -> {output file name: garminconnect method}
DAILY_CALLS = {
    "hrv": {"hrv": "get_hrv_data"},
    "sleep": {"sleep": "get_sleep_data"},
    "stress": {"stress": "get_stress_data", "all_day_stress": "get_all_day_stress"},
    "steps": {"steps": "get_steps_data"},
}

ACTIVITY_CALLS = {
    "activity": "get_activity",
    "details": "get_activity_details",
    "splits": "get_activity_splits",
    "hr_zones": "get_activity_hr_in_timezones",
}

# Fields that are present even on days when the watch was not worn.
METADATA_KEYS = {
    "userProfilePK", "userProfilePk", "userProfileId", "calendarDate",
    "startTimestampGMT", "endTimestampGMT", "startTimestampLocal", "endTimestampLocal",
    "stressValueDescriptorsDTOList", "bodyBatteryValueDescriptorsDTOList",
    "stressChartValueOffset", "stressChartYAxisOrigin",
}


def parse_args(argv: list[str] | None = None) -> argparse.Namespace:
    p = argparse.ArgumentParser(description="Batch export of your own Garmin Connect data.")
    p.add_argument("--start", required=True, type=date.fromisoformat, help="first day, YYYY-MM-DD")
    p.add_argument("--end", default=date.today(), type=date.fromisoformat,
                   help="last day, YYYY-MM-DD (default: today)")
    p.add_argument("--datasets", default=",".join(ALL_DATASETS),
                   help=f"comma-separated subset of: {', '.join(ALL_DATASETS)} (default: all)")
    p.add_argument("--activity-types", default=None, help="Garmin activity type, e.g. running")
    p.add_argument("--activity-files", action="store_true",
                   help="also download the original device file of each activity (zip)")
    p.add_argument("--out", default="out", type=Path, help="output folder (default: ./out)")
    p.add_argument("--resume", action="store_true", help="skip files already exported")
    p.add_argument("--token", default=None,
                   help="session folder: created at first login, reused afterwards")
    p.add_argument("--delay", default=1.0, type=float, help="seconds between API calls")
    p.add_argument("-v", "--verbose", action="store_true")
    args = p.parse_args(argv)

    args.datasets = {d.strip() for d in args.datasets.split(",") if d.strip()}
    unknown = args.datasets - set(ALL_DATASETS)
    if unknown:
        p.error(f"unknown datasets: {', '.join(sorted(unknown))}")
    if args.end < args.start:
        p.error("--end must not be earlier than --start")
    args.delay = max(0.0, args.delay)
    return args


def connect(token: str | None) -> Garmin:
    """Log in, reusing a saved session when there is one."""
    email, password = os.getenv("GARMIN_EMAIL"), os.getenv("GARMIN_PASSWORD")
    if not (email and password) and not (token and Path(token).expanduser().exists()):
        sys.exit("Missing credentials: set GARMIN_EMAIL and GARMIN_PASSWORD in .env")
    client = Garmin(
        email, password,
        is_cn=os.getenv("GARMIN_DOMAIN", "garmin.com").lower().endswith(".cn"),
        prompt_mfa=lambda: input("Garmin MFA code: ").strip(),
    )
    client.login(tokenstore=token)
    log.info("Connected.")
    return client


def call(fn, *args, delay: float = 1.0):
    """Call the API politely: fixed delay, a few retries, long waits when rate-limited."""
    attempt, rate_wait = 0, RATE_LIMIT_BASE_WAIT
    time.sleep(delay)
    while True:
        try:
            return fn(*args)
        except GarminConnectTooManyRequestsError:
            log.warning("Rate-limited by Garmin, waiting %ds", rate_wait)
            time.sleep(rate_wait)
            rate_wait = min(rate_wait * 2, RATE_LIMIT_MAX_WAIT)
        except Exception as exc:  # the API is unofficial: any error may be transient
            attempt += 1
            if attempt >= MAX_ATTEMPTS:
                log.error("Giving up after %d attempts: %s", attempt, exc)
                return None
            log.warning("API error (%s), retrying", exc)
            time.sleep(2 ** attempt)


def has_data(value) -> bool:
    """False for the null-filled structures Garmin returns when the watch was not worn."""
    if isinstance(value, dict):
        return any(has_data(v) for k, v in value.items() if k not in METADATA_KEYS)
    if isinstance(value, list):
        return any(has_data(v) for v in value)
    return value not in (None, "", False)


def write_json(path: Path, data) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(data, ensure_ascii=False, indent=2, default=str), encoding="utf-8")


def done(path: Path, resume: bool) -> bool:
    return resume and path.exists() and path.stat().st_size > 0


def export_day(client, day: date, args) -> dict:
    """Export the daily datasets of one day and report what happened to each file."""
    report = {"date": day.isoformat()}
    for dataset in ALL_DATASETS:
        if dataset not in args.datasets:
            continue
        for name, method in DAILY_CALLS.get(dataset, {}).items():
            target = args.out / day.isoformat() / f"{name}.json"
            if done(target, args.resume):
                report[name] = "skipped"
                continue
            data = call(getattr(client, method), day.isoformat(), delay=args.delay)
            if data is None:
                report[name] = "unavailable"
            elif not has_data(data):
                report[name] = "empty"
            else:
                write_json(target, data)
                report[name] = "exported"
    log.info("%s", report)
    return report


def export_activities(client, args) -> list[dict]:
    """Export every activity of the period, one folder per activity."""
    found = call(client.get_activities_by_date, args.start.isoformat(), args.end.isoformat(),
                 args.activity_types, delay=args.delay) or []
    log.info("%d activities found", len(found))
    index = []
    for item in found:
        aid = str(item["activityId"])
        folder = args.out / "activities" / aid
        for name, method in ACTIVITY_CALLS.items():
            target = folder / f"{name}.json"
            if done(target, args.resume):
                continue
            data = call(getattr(client, method), aid, delay=args.delay)
            if data is not None:
                write_json(target, data)
        if args.activity_files:
            target = folder / "original.zip"
            if not done(target, args.resume):
                raw = call(client.download_activity, aid,
                           Garmin.ActivityDownloadFormat.ORIGINAL, delay=args.delay)
                if raw:
                    folder.mkdir(parents=True, exist_ok=True)
                    target.write_bytes(raw)
        index.append({
            "activity_id": aid,
            "type": (item.get("activityType") or {}).get("typeKey"),
            "start_time": item.get("startTimeLocal"),
            "duration_seconds": item.get("duration"),
            "distance_meters": item.get("distance"),
        })
    return index


def run(client, args) -> None:
    if args.datasets & set(DAILY_CALLS):
        days = (args.end - args.start).days + 1
        report = []
        try:
            for i in range(days):
                report.append(export_day(client, args.start + timedelta(days=i), args))
        finally:  # keep the index of what was exported, even when interrupted
            write_json(args.out / "index.json", report)
    if "activities" in args.datasets:
        write_json(args.out / "activities_index.json", export_activities(client, args))


def main() -> None:
    args = parse_args()
    logging.basicConfig(level=logging.DEBUG if args.verbose else logging.INFO,
                        format="%(asctime)s %(levelname)s %(message)s")
    load_dotenv()
    try:
        run(connect(args.token), args)
    except KeyboardInterrupt:
        sys.exit("Interrupted. Run again with --resume to continue.")


if __name__ == "__main__":
    main()
