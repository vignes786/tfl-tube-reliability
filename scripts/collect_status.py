"""Take one snapshot of London Underground line status from the TfL Unified API.

Run every 15 minutes by GitHub Actions (.github/workflows/collect.yml). Each run
appends one row per line status to data/status/YYYY-MM.csv, so the monthly files
build up a time series of how every tube line was running.

The API works without a key at low volume. If TFL_APP_KEY is set (a free key
from https://api-portal.tfl.gov.uk/) it is sent as app_key to get a higher limit.
"""
from __future__ import annotations

import argparse
import csv
import json
import os
import sys
import time
from datetime import datetime, timezone
from pathlib import Path

import requests

API = "https://api.tfl.gov.uk/Line/Mode/tube/Status"
EXPECTED_LINES = {
    "bakerloo", "central", "circle", "district", "hammersmith-city", "jubilee",
    "metropolitan", "northern", "piccadilly", "victoria", "waterloo-city",
}
FIELDS = [
    "snapshot_utc", "line_id", "line_name", "status_severity",
    "status_description", "category", "is_now", "valid_from", "valid_to", "reason",
]


def fetch(retries: int = 4) -> list[dict]:
    params = {}
    if os.environ.get("TFL_APP_KEY"):
        params["app_key"] = os.environ["TFL_APP_KEY"]
    last_error = None
    for attempt in range(retries):
        try:
            r = requests.get(API, params=params, timeout=30,
                             headers={"User-Agent": "tfl-tube-reliability (portfolio project)"})
            if r.status_code == 200:
                return r.json()
            last_error = f"HTTP {r.status_code}: {r.text[:200]}"
        except requests.RequestException as e:  # network blip: retry
            last_error = repr(e)
        time.sleep(5 * 2 ** attempt)
    raise RuntimeError(f"TfL API failed after {retries} attempts: {last_error}")


def flatten(lines: list[dict], snapshot_utc: str) -> list[dict]:
    """One row per (line, status). A line with Good Service has exactly one row."""
    rows = []
    for line in lines:
        for st in line.get("lineStatuses", []) or [{}]:
            periods = st.get("validityPeriods") or [{}]
            now = next((p for p in periods if p.get("isNow")), periods[0])
            disruption = st.get("disruption") or {}
            rows.append({
                "snapshot_utc": snapshot_utc,
                "line_id": line["id"],
                "line_name": line.get("name", line["id"]),
                "status_severity": st.get("statusSeverity", ""),
                "status_description": st.get("statusSeverityDescription", ""),
                "category": disruption.get("category", ""),
                # A status with no validity periods is a current status.
                "is_now": bool(now.get("isNow", not st.get("validityPeriods"))),
                "valid_from": now.get("fromDate", ""),
                "valid_to": now.get("toDate", ""),
                "reason": " ".join((st.get("reason") or "").split()),
            })
    return rows


def validate(lines: list[dict]) -> None:
    got = {l.get("id") for l in lines}
    missing = EXPECTED_LINES - got
    if missing:
        raise ValueError(f"API response is missing lines: {sorted(missing)}")
    for l in lines:
        if not l.get("lineStatuses"):
            raise ValueError(f"{l['id']} has no lineStatuses")


def append(rows: list[dict], out_dir: Path, when: datetime) -> Path:
    out_dir.mkdir(parents=True, exist_ok=True)
    path = out_dir / f"{when:%Y-%m}.csv"
    new = not path.exists()
    with path.open("a", newline="", encoding="utf-8") as f:
        w = csv.DictWriter(f, fieldnames=FIELDS)
        if new:
            w.writeheader()
        w.writerows(rows)
    return path


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--out", default="data/status", type=Path)
    ap.add_argument("--from-file", type=Path, help="use a saved API response instead of calling TfL")
    ap.add_argument("--save-raw", type=Path, help="also save the raw JSON response here")
    args = ap.parse_args(argv)

    when = datetime.now(timezone.utc).replace(microsecond=0)
    lines = json.loads(args.from_file.read_text()) if args.from_file else fetch()
    validate(lines)
    if args.save_raw:
        args.save_raw.parent.mkdir(parents=True, exist_ok=True)
        args.save_raw.write_text(json.dumps(lines, indent=1))
    rows = flatten(lines, when.isoformat().replace("+00:00", "Z"))
    path = append(rows, args.out, when)
    bad = sum(r["status_severity"] != 10 for r in rows)
    print(f"{when:%Y-%m-%d %H:%M}Z  {len(lines)} lines, {bad} non-good statuses -> {path}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
