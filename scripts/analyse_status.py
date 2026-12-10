"""Turn the 15-minute status snapshots into reliability metrics per tube line.

Method (see README for the reasoning):
  * Each snapshot stands for the time until the next one, capped at MAX_GAP so a
    missed GitHub Actions run does not stretch one reading over hours.
  * A line's state at a snapshot is its worst current status.
  * "Service Closed" (overnight, no trains) is removed: we only measure time
    when the line is supposed to be running.
  * Unplanned disruption = delays, reduced service or suspensions that are NOT
    tagged as planned engineering work. Planned closures are reported separately.
  * An incident = a run of consecutive disrupted snapshots on one line. A gap of
    more than MAX_GAP between readings ends the incident.
"""
from __future__ import annotations

import argparse
import json
import re
from pathlib import Path

import pandas as pd

MAX_GAP = pd.Timedelta(minutes=20)
DEFAULT_STEP = pd.Timedelta(minutes=15)
LONDON = "Europe/London"

# TfL severity codes (from /Line/Meta/Severity, mode tube).
STATE_BY_SEVERITY = {
    10: "good", 18: "good", 19: "good",          # Good Service / No Issues / Information
    9: "minor_delays", 6: "severe_delays", 7: "reduced_service",
    3: "part_suspended", 2: "suspended", 1: "closed", 16: "suspended",
    5: "part_closure", 4: "planned_closure", 11: "part_closure",
    20: "service_closed", 0: "special_service", 8: "other", 12: "other",
    13: "other", 14: "reduced_service", 15: "other", 17: "minor_delays",
}
# Worst first: used to pick a line's state when it has several statuses at once.
STATE_RANK = ["suspended", "closed", "part_suspended", "severe_delays", "reduced_service",
              "minor_delays", "planned_closure", "part_closure", "special_service", "other",
              "good", "service_closed"]
UNPLANNED = {"suspended", "part_suspended", "severe_delays", "reduced_service", "minor_delays"}
PLANNED = {"planned_closure", "part_closure", "closed"}

# Cause of an unplanned disruption, read from the phrase after "due to" in TfL's text.
# Order matters: first match wins.
CAUSES = [
    ("Signal failure", r"signal"),
    ("Train or staff shortage", r"train cancellation|shortage of|staff (shortage|availability)|"
                                             r"unavailability of|lack of (train )?(operators|drivers|staff)"),
    ("Faulty train", r"faulty train|train fault|defective train|broken[- ]down train"),
    ("Customer incident", r"customer|passenger|person (taken )?ill|unwell|medical"),
    ("Person on the track", r"person on the track|trespass"),
    ("Police / security", r"police|security|suspect"),
    ("Power failure", r"power"),
    ("Engineering work overrun", r"engineering|overrun|late finish"),
    ("Track or points fault", r"track|points|rail|flood|structur|tunnel|bridge"),
    ("Fire or smoke alert", r"fire|smoke"),
    ("Industrial action", r"strike|industrial action"),
    ("Weather / leaf fall", r"weather|\bheat\b|snow|\bice\b|icy|\bwinds?\b|storm|leaf|leaves|adhesion"),
    ("Station or other issue", r"station|escalator|lift|congestion|overcrowd"),
]
DUE_TO = re.compile(r"due to (.+?)(?:\.|$)", re.I)
CAUSED_BY = re.compile(r"caused by (.+?)(?:\.|$)", re.I)


def _match(phrase: str) -> str | None:
    for label, pattern in CAUSES:
        if re.search(pattern, phrase.lower()):
            return label
    return None


def classify_cause(reason: str) -> str:
    """Cause of a disruption from TfL's free text.

    The root cause wins: "due to a shortage of trains caused by leaf fall" is leaf fall.
    """
    if not isinstance(reason, str) or not reason.strip():
        return "Not stated"
    m = DUE_TO.search(reason)
    if m:
        root = CAUSED_BY.search(m.group(1))
        for phrase in ([root.group(1)] if root else []) + [m.group(1)]:
            label = _match(phrase)
            if label:
                return label
        return "Other / not stated"
    return _match(reason) or "Not stated"


def load(status_dir: Path) -> pd.DataFrame:
    files = sorted(status_dir.glob("*.csv"))
    if not files:
        raise SystemExit(f"No status files in {status_dir}")
    df = pd.concat((pd.read_csv(f, dtype={"reason": "string", "category": "string"}) for f in files),
                   ignore_index=True)
    df["snapshot_utc"] = pd.to_datetime(df["snapshot_utc"], utc=True)
    df["is_now"] = df["is_now"].astype(str).str.lower().eq("true")
    df["category"] = df["category"].fillna("")
    df["reason"] = df["reason"].fillna("")
    return df


def line_states(df: pd.DataFrame) -> pd.DataFrame:
    """One row per (snapshot, line): the worst current state, its cause and weight in minutes."""
    cur = df[df["is_now"]].copy()
    cur["state"] = cur["status_severity"].map(STATE_BY_SEVERITY).fillna("other")
    # A delay or suspension that TfL tags as planned work counts as planned.
    planned_tag = cur["category"].str.lower().eq("plannedwork")
    cur.loc[planned_tag & cur["state"].isin(UNPLANNED), "state"] = "part_closure"
    cur["rank"] = cur["state"].map({s: i for i, s in enumerate(STATE_RANK)})
    cur = cur.sort_values("rank").drop_duplicates(["snapshot_utc", "line_id"], keep="first")

    # Lines with no current status at all at a snapshot (all statuses future-dated) are good.
    snaps = df[["snapshot_utc"]].drop_duplicates()
    lines = df[["line_id", "line_name"]].drop_duplicates("line_id")
    grid = snaps.merge(lines, how="cross")
    st = grid.merge(cur[["snapshot_utc", "line_id", "state", "status_description", "reason"]],
                    on=["snapshot_utc", "line_id"], how="left")
    st["state"] = st["state"].fillna("good")
    st["reason"] = st["reason"].fillna("")

    # Time weight: minutes until the next snapshot, capped.
    t = snaps["snapshot_utc"].sort_values().reset_index(drop=True)
    step = (t.shift(-1) - t).fillna(DEFAULT_STEP).clip(upper=MAX_GAP)
    weights = pd.Series(step.dt.total_seconds().values / 60, index=pd.DatetimeIndex(t))
    st["minutes"] = st["snapshot_utc"].map(weights)
    gap_after = pd.Series(((t.shift(-1) - t).fillna(pd.Timedelta(0)) > MAX_GAP).values, index=pd.DatetimeIndex(t))
    st["gap_after"] = st["snapshot_utc"].map(gap_after)

    st["unplanned"] = st["state"].isin(UNPLANNED)
    st["planned"] = st["state"].isin(PLANNED)
    st["in_service"] = st["state"].ne("service_closed")
    st["cause"] = st["reason"].where(st["unplanned"], "").map(classify_cause).where(st["unplanned"], "")
    local = st["snapshot_utc"].dt.tz_convert(LONDON)
    st["hour"] = local.dt.hour
    st["weekday"] = local.dt.dayofweek  # 0 = Monday
    return st.sort_values(["line_id", "snapshot_utc"]).reset_index(drop=True)


def incidents(st: pd.DataFrame) -> pd.DataFrame:
    """Runs of consecutive unplanned-disrupted snapshots per line."""
    out = []
    for line_id, g in st[st["in_service"]].groupby("line_id", sort=False):
        g = g.sort_values("snapshot_utc")
        prev_t, prev_bad, prev_gap = None, False, False
        cur = None
        for row in g.itertuples(index=False):
            contiguous = prev_t is not None and not prev_gap and (row.snapshot_utc - prev_t) <= MAX_GAP
            if row.unplanned:
                if cur is None or not (prev_bad and contiguous):
                    if cur is not None:
                        out.append(cur)
                    cur = {"line_id": line_id, "line_name": row.line_name, "start_utc": row.snapshot_utc,
                           "minutes": 0.0, "worst": row.state, "causes": {}, "first_reason": row.reason}
                cur["minutes"] += row.minutes
                cur["end_utc"] = row.snapshot_utc
                if STATE_RANK.index(row.state) < STATE_RANK.index(cur["worst"]):
                    cur["worst"] = row.state
                cur["causes"][row.cause] = cur["causes"].get(row.cause, 0) + row.minutes
            elif cur is not None:
                out.append(cur)
                cur = None
            prev_t, prev_bad, prev_gap = row.snapshot_utc, row.unplanned, row.gap_after
        if cur is not None:
            out.append(cur)
    inc = pd.DataFrame(out)
    if inc.empty:
        return pd.DataFrame(columns=["line_id", "line_name", "start_utc", "end_utc", "minutes", "worst", "cause"])
    # An incident's cause is the one stated for most of its minutes, preferring a stated cause.
    def main_cause(c: dict) -> str:
        stated = {k: v for k, v in c.items() if k not in ("Not stated", "Other / not stated")}
        pool = stated or c
        return max(pool, key=pool.get)
    inc["cause"] = inc["causes"].map(main_cause)
    return inc.drop(columns="causes")


def summarise(st: pd.DataFrame, inc: pd.DataFrame) -> dict:
    svc = st[st["in_service"]]
    per_line = []
    for (line_id, name), g in svc.groupby(["line_id", "line_name"]):
        total = g["minutes"].sum()
        li = inc[inc["line_id"] == line_id]
        per_line.append({
            "line_id": line_id, "line": name,
            "hours_observed": round(total / 60, 1),
            "pct_good": round(100 * g.loc[g["state"] == "good", "minutes"].sum() / total, 2),
            "pct_unplanned": round(100 * g.loc[g["unplanned"], "minutes"].sum() / total, 2),
            "pct_severe_or_worse": round(100 * g.loc[g["state"].isin(
                {"severe_delays", "part_suspended", "suspended"}), "minutes"].sum() / total, 2),
            "pct_planned_closure": round(100 * g.loc[g["planned"], "minutes"].sum() / total, 2),
            "incidents": int(len(li)),
            "incidents_per_100h": round(100 * len(li) / (total / 60), 2) if total else None,
            "median_incident_min": float(li["minutes"].median()) if len(li) else None,
        })
    per_line.sort(key=lambda r: -r["pct_unplanned"])

    bad = svc[svc["unplanned"]]
    causes = (bad.groupby("cause")["minutes"].sum().sort_values(ascending=False) / bad["minutes"].sum() * 100)
    by_hour = (svc.assign(b=svc["minutes"] * svc["unplanned"]).groupby("hour")[["b", "minutes"]].sum())
    heat = (svc.assign(b=svc["minutes"] * svc["unplanned"])
               .groupby(["weekday", "hour"])[["b", "minutes"]].sum())
    t = st["snapshot_utc"]
    snaps = t.drop_duplicates().sort_values()
    span_h = (snaps.iloc[-1] - snaps.iloc[0]).total_seconds() / 3600
    return {
        "first_snapshot_utc": snaps.iloc[0].isoformat(),
        "last_snapshot_utc": snaps.iloc[-1].isoformat(),
        "snapshots": int(len(snaps)),
        "coverage_pct": round(100 * (len(snaps) - 1) * 15 / 60 / span_h, 1) if span_h else None,
        "network_pct_unplanned": round(100 * bad["minutes"].sum() / svc["minutes"].sum(), 2),
        "lines": per_line,
        "causes_pct_of_disrupted_time": {k: round(v, 1) for k, v in causes.items()},
        "by_hour_pct_unplanned": {int(h): round(100 * r.b / r.minutes, 2) for h, r in by_hour.iterrows()},
        "heatmap_pct_unplanned": [[int(d), int(h), round(100 * r.b / r.minutes, 2)]
                                  for (d, h), r in heat.iterrows()],
        "longest_incidents": [
            {"line": r.line_name, "start_utc": r.start_utc.isoformat(), "minutes": round(r.minutes),
             "worst": r.worst, "cause": r.cause, "reason": r.first_reason}
            for r in inc.sort_values("minutes", ascending=False).head(10).itertuples()],
    }


def current(df: pd.DataFrame) -> list[dict]:
    """Statuses in force at the latest snapshot (future-dated planned work left out).
    A line whose statuses are all future-dated is shown as Good Service."""
    last = df[df["snapshot_utc"] == df["snapshot_utc"].max()]
    out = [{"line_id": r.line_id, "line": r.line_name, "severity": int(r.status_severity),
            "status": r.status_description, "category": r.category, "reason": r.reason}
           for r in last[last["is_now"]].itertuples()]
    for line_id, name in last[["line_id", "line_name"]].drop_duplicates().itertuples(index=False):
        if not any(o["line_id"] == line_id for o in out):
            out.append({"line_id": line_id, "line": name, "severity": 10, "status": "Good Service",
                        "category": "", "reason": ""})
    return out


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--status-dir", default="data/status", type=Path)
    ap.add_argument("--out", default="docs/data/live.json", type=Path)
    ap.add_argument("--incidents-csv", default="data/processed/incidents.csv", type=Path)
    args = ap.parse_args(argv)

    df = load(args.status_dir)
    st = line_states(df)
    inc = incidents(st)
    summary = summarise(st, inc)
    summary["now"] = current(df)
    args.out.parent.mkdir(parents=True, exist_ok=True)
    args.out.write_text(json.dumps(summary, indent=1))
    args.incidents_csv.parent.mkdir(parents=True, exist_ok=True)
    inc.to_csv(args.incidents_csv, index=False)
    print(f"{summary['snapshots']} snapshots, {len(inc)} incidents, "
          f"network unplanned {summary['network_pct_unplanned']}% -> {args.out}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
