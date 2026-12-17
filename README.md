# garmin-export

Get your own Garmin Connect data out as plain JSON files, so that an AI assistant or a script can analyse it.

## Why

Garmin Connect shows charts, but it is hard to ask it a question such as "does my sleep affect my recovery two days later?". This script exports the detailed data to your own computer. From there, you choose what to analyse and what to share.

## What it exports

| Dataset | Content |
|---|---|
| `hrv` | Overnight heart rate variability: summary and individual readings |
| `sleep` | Sleep stages, movement, breathing |
| `stress` | Stress levels through the day |
| `steps` | Steps by short interval |
| `activities` | Summary, detailed metrics, splits and time in heart rate zones, plus the original device file on request |

## Use

```bash
pip install -r requirements.txt
cp .env.example .env        # then fill in your Garmin login

# Everything, for one month
python fetch_garmin.py --start 2024-01-01 --end 2024-01-31 --token garmin_session

# Runs only, with the original files, resuming an interrupted export
python fetch_garmin.py --start 2024-01-01 --end 2024-12-31 \
    --datasets activities --activity-types running --activity-files --resume
```

`--token` keeps the session, so that you do not log in again each time. If your account uses two-factor authentication, the script asks for the code at first login.

Files are written to `out/`, with one folder per day and one per activity. `out/index.json` says what was exported, empty or unavailable for each day.

## Design choices

- **Your data stays with you.** Login details stay in a local `.env` file. Exports, sessions and credentials are excluded from Git.
- **Gentle on the service.** One call per second by default, with longer waits when Garmin limits the rate.
- **Built to be interrupted.** `--resume` picks up where the last run stopped.
- **Empty days are reported, not saved.** They would otherwise distort an analysis.

## Tests

```bash
pip install pytest
pytest
```

The tests run offline on invented values. No real data is included in this repository.

## Limits

This script relies on [garminconnect](https://github.com/cyberjunky/python-garminconnect), an unofficial library. Garmin can change its service without notice. This project is not affiliated with Garmin.

## How it was made

I defined the need, the rules and the checks. The code was written with AI coding tools, under my direction.
