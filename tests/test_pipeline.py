"""Unit tests for the collector and the reliability maths, on hand-made API responses."""
import sys
from pathlib import Path

import pandas as pd
import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
import analyse_status as A  # noqa: E402
import collect_status as C  # noqa: E402

LINES = sorted(C.EXPECTED_LINES)


def api_response(overrides=None):
    """Every line Good Service, except the ones in overrides: {line_id: [status dicts]}."""
    overrides = overrides or {}
    out = []
    for lid in LINES:
        statuses = overrides.get(lid, [{"statusSeverity": 10, "statusSeverityDescription": "Good Service",
                                        "validityPeriods": []}])
        out.append({"id": lid, "name": lid.title(), "lineStatuses": statuses})
    return out


def delay(sev=9, desc="Minor Delays", reason="Minor delays due to a signal failure at Oval.",
          category="RealTime", now=True):
    return {"statusSeverity": sev, "statusSeverityDescription": desc, "reason": reason,
            "disruption": {"category": category},
            "validityPeriods": [{"fromDate": "2026-12-01T08:00:00Z", "toDate": "2026-12-01T09:00:00Z",
                                 "isNow": now}]}


def frame(snapshots):
    """snapshots: list of (iso time, overrides) -> raw dataframe as load() would return."""
    rows = []
    for ts, ov in snapshots:
        rows += C.flatten(api_response(ov), ts)
    df = pd.DataFrame(rows)
    df["snapshot_utc"] = pd.to_datetime(df["snapshot_utc"], utc=True)
    return df


def test_flatten_one_row_per_good_line():
    rows = C.flatten(api_response(), "2026-12-01T08:00:00Z")
    assert len(rows) == 11 and all(r["status_severity"] == 10 and r["is_now"] for r in rows)


def test_validate_catches_missing_line():
    with pytest.raises(ValueError):
        C.validate(api_response()[:-1])


@pytest.mark.parametrize("reason,expected", [
    ("Minor delays due to an earlier signal failure at Earl's Court.", "Signal failure"),
    ("Severe delays due to train cancellations. Tickets accepted on buses.", "Train or staff shortage"),
    ("Minor delays due to a shortage of train operators.", "Train or staff shortage"),
    ("No service between X and Y due to a customer incident.", "Customer incident"),
    ("Minor delays due to an earlier faulty train at Brixton.", "Faulty train"),
    ("Minor delays due to a person on the track at Leyton.", "Person on the track"),
    ("Minor delays on the line.", "Not stated"),
    # Real text from 10 Dec 2026: the root cause after "caused by" wins.
    ("Piccadilly Line: No service between Rayners Lane and Uxbridge due to shortage of available "
     "trains caused by significant leaf fall. Please use the Metropolitan line.", "Weather / leaf fall"),
    ("Minor delays due to a late finish of engineering works at Acton Town.", "Engineering work overrun"),
    ("Minor delays due to a faulty train at Heathrow.", "Faulty train"),
    ("Severe delays due to an earlier fire alert at Camden Town.", "Fire or smoke alert"),
    ("", "Not stated"),
])
def test_classify_cause(reason, expected):
    assert A.classify_cause(reason) == expected


def test_time_weighting_and_incident():
    snaps = [
        ("2026-12-01T08:00:00Z", {}),
        ("2026-12-01T08:15:00Z", {"victoria": [delay()]}),
        ("2026-12-01T08:30:00Z", {"victoria": [delay(6, "Severe Delays")]}),
        ("2026-12-01T08:45:00Z", {}),
    ]
    st = A.line_states(frame(snaps))
    v = st[st.line_id == "victoria"]
    assert v["minutes"].tolist() == [15, 15, 15, 15]
    assert v["unplanned"].tolist() == [False, True, True, False]
    inc = A.incidents(st)
    assert len(inc) == 1
    r = inc.iloc[0]
    assert r.minutes == 30 and r.worst == "severe_delays" and r.cause == "Signal failure"


def test_gap_is_capped_and_breaks_incident():
    snaps = [
        ("2026-12-01T08:00:00Z", {"central": [delay()]}),
        ("2026-12-01T10:00:00Z", {"central": [delay()]}),   # 2 h missing runs
    ]
    st = A.line_states(frame(snaps))
    c = st[st.line_id == "central"]
    assert c["minutes"].iloc[0] == 20  # capped, not 120
    assert len(A.incidents(st)) == 2


def test_planned_work_and_night_closure_not_counted_as_unplanned():
    snaps = [
        ("2026-12-01T01:30:00Z", {lid: [{"statusSeverity": 20, "statusSeverityDescription": "Service Closed",
                                         "validityPeriods": []}] for lid in LINES}),
        ("2026-12-06T10:00:00Z", {"district": [delay(5, "Part Closure", "Part closure for engineering works.",
                                                     "PlannedWork")],
                                  "jubilee": [delay(9, "Minor Delays", "Minor delays due to works.", "PlannedWork")]}),
    ]
    st = A.line_states(frame(snaps))
    assert not st["unplanned"].any()
    assert st.loc[st.state == "service_closed", "in_service"].eq(False).all()
    assert st.loc[st.line_id.isin(["district", "jubilee"]) & st.in_service, "planned"].all()


def test_worst_status_wins_and_future_status_ignored():
    snaps = [("2026-12-01T08:00:00Z", {"northern": [
        delay(9, "Minor Delays"),
        delay(2, "Suspended", "Suspended due to a fire alert.", now=False),   # future-dated, ignore
        delay(6, "Severe Delays", "Severe delays due to a customer incident."),
    ]})]
    st = A.line_states(frame(snaps))
    n = st[st.line_id == "northern"].iloc[0]
    assert n.state == "severe_delays" and n.cause == "Customer incident"


def test_summary_percentages(tmp_path):
    snaps = [(f"2026-12-01T{8 + i // 4:02d}:{15 * (i % 4):02d}:00Z",
              {"bakerloo": [delay()]} if i < 2 else {}) for i in range(8)]
    st = A.line_states(frame(snaps))
    s = A.summarise(st, A.incidents(st))
    bak = next(l for l in s["lines"] if l["line_id"] == "bakerloo")
    assert bak["pct_unplanned"] == 25.0 and bak["incidents"] == 1
    assert s["network_pct_unplanned"] == round(100 * 2 / (8 * 11), 2)
    assert s["coverage_pct"] == 100.0


FIXTURES = Path(__file__).parent / "fixtures"


def test_real_api_response_parses():
    """A real /Line/Mode/tube/Status response saved on 10 Dec 2026 (Central severe+minor
    delays, Piccadilly part suspended, the rest Good Service)."""
    import json
    lines = json.loads((FIXTURES / "line_status_2026-12-10.json").read_text())
    C.validate(lines)
    rows = C.flatten(lines, "2026-12-10T12:42:00Z")
    df = pd.DataFrame(rows)
    df["snapshot_utc"] = pd.to_datetime(df["snapshot_utc"], utc=True)
    st = A.line_states(df).set_index("line_id")
    assert st.loc["central", "state"] == "severe_delays"      # worst of its two statuses
    assert st.loc["piccadilly", "state"] == "part_suspended"
    assert st.loc["piccadilly", "cause"] == "Weather / leaf fall"
    assert st.loc["central", "cause"] == "Train or staff shortage"
    assert st["unplanned"].sum() == 2 and (st.drop(["central", "piccadilly"])["state"] == "good").all()
    assert set(df["category"]) <= {"", "RealTime", "PlannedWork", "Information"}


def test_every_tube_severity_code_is_mapped():
    """Codes from /Line/Meta/Severity (mode tube), saved 10 Dec 2026."""
    import json
    meta = json.loads((FIXTURES / "severity_meta_2026-12-10.json").read_text())
    tube = {m["severityLevel"]: m["description"] for m in meta if m["modeName"] == "tube"}
    assert set(tube) <= set(A.STATE_BY_SEVERITY), set(tube) - set(A.STATE_BY_SEVERITY)
    assert tube[10] == "Good Service" and tube[20] == "Service Closed" and tube[6] == "Severe Delays"


def test_percentages_match_a_plain_python_recount():
    """Double-check: random snapshots with uneven gaps, re-counted minute by minute in plain
    Python (no pandas), must give the same % disrupted per line as analyse_status."""
    import random
    from datetime import datetime, timedelta, timezone
    rng = random.Random(7)
    t = datetime(2026, 12, 1, 5, 0, tzinfo=timezone.utc)
    choices = [None, None, None, (9, "Minor Delays", "RealTime"), (6, "Severe Delays", "RealTime"),
               (5, "Part Closure", "PlannedWork"), (20, "Service Closed", "")]
    snaps, truth = [], []
    for _ in range(150):
        ov, row = {}, {}
        for lid in LINES:
            c = rng.choice(choices)
            row[lid] = c
            if c:
                ov[lid] = [delay(c[0], c[1], "Delays due to a signal failure.", c[2])]
        snaps.append((t.isoformat().replace("+00:00", "Z"), ov))
        truth.append((t, row))
        t += timedelta(minutes=rng.choice([14, 15, 15, 16, 30, 120]))
    s = A.summarise(*(lambda st: (st, A.incidents(st)))(A.line_states(frame(snaps))))
    for line in s["lines"]:
        lid, bad, total = line["line_id"], 0, 0
        for i, (when, row) in enumerate(truth):
            gap = (truth[i + 1][0] - when).total_seconds() / 60 if i + 1 < len(truth) else 15
            minutes = min(gap, 20)
            c = row[lid]
            if c and c[1] == "Service Closed":
                continue
            total += minutes
            if c and c[2] == "RealTime":
                bad += minutes
        assert line["pct_unplanned"] == round(100 * bad / total, 2), lid
