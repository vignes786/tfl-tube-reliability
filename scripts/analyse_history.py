"""Historical reliability of each tube line, 2003/04 - 2018/19, from TfL's performance almanac.

Main measure: Lost Customer Hours (LCH). TfL's estimate of the extra time passengers
spend travelling because of any disruption of 2 minutes or more. One delayed train at
rush hour on a busy line costs more LCH than the same delay late at night on a quiet one,
so LCH measures harm to passengers, not just the number of incidents.

Why it stops at 2018/19:
  * TfL changed the LCH method in 2019, so 2019/20 is not comparable with earlier years.
  * TfL stopped publishing LCH after 2019/20 period 12 (Covid broke the demand model).

Reads data/history/almanac_long.csv (from extract_history.py) and writes
docs/data/history.json for the dashboard plus a few CSVs in data/history/.
"""
from __future__ import annotations

import argparse
import json
from pathlib import Path

import pandas as pd

LINES = ["Bakerloo", "Central", "Circle + H&C", "District", "Jubilee", "Metropolitan",
         "Northern", "Piccadilly", "Victoria", "Waterloo & City"]
RECENT = (2014, 2018)       # last five full years: 2014/15 - 2018/19
EARLY = (2003, 2007)        # first five years: 2003/04 - 2007/08

# TfL's 22 cause codes, grouped into causes a passenger would recognise.
CAUSE_GROUP = {
    "Fleet": "Train faults",
    "Signals": "Signals",
    "ATP / ATO": "Signals",                       # automatic train protection / operation
    "Track & Civils": "Track and infrastructure",
    "Power Failure": "Track and infrastructure",
    "Gas / Water / Sewage": "Track and infrastructure",
    "External Properties": "Track and infrastructure",
    "Bridge Strike": "Track and infrastructure",
    "Transplant Operations": "Track and infrastructure",  # engineering trains
    "Customers & Public": "Passengers and public",
    "Crowding": "Passengers and public",
    "Vandalism": "Passengers and public",
    "Animals / Pests": "Passengers and public",
    "Staff": "Staff and operations",
    "Staff - Absence or Shortage": "Staff shortages",
    "Other LU Operations": "Staff and operations",
    "Staff Industrial Action": "Strikes",
    "Safety & Security": "Security alerts",
    "Stations": "Stations",
    "National Rail Operations": "Other",
    "Weather": "Weather",
    "Other": "Other",
}


def fy_label(start: int) -> str:
    return f"{start}/{str(start + 1)[2:]}"


def load(path: Path) -> pd.DataFrame:
    df = pd.read_csv(path)
    df["line"] = df["line"].fillna("")
    df["category"] = df["category"].fillna("")
    return df


def annual_by_line(df: pd.DataFrame) -> pd.DataFrame:
    lch = df[df["metric"] == "lch"]
    out = lch.pivot_table(index="fy_start", columns="line", values="value", aggfunc="sum")
    n = lch[lch["line"] == "NETWORK"].groupby("fy_start")["period"].nunique()
    assert (n == 13).all(), f"incomplete years: {n[n != 13].to_dict()}"
    return out


def window(df: pd.DataFrame, metric: str, years: tuple[int, int]) -> pd.DataFrame:
    return df[(df["metric"] == metric) & df["fy_start"].between(*years)]


def line_table(df: pd.DataFrame, years=RECENT) -> pd.DataFrame:
    lch = window(df, "lch", years).groupby("line")["value"].sum()
    km = window(df, "operated_km", years).groupby("line")["value"].sum()
    sched = window(df, "scheduled_km", years).groupby("line")["value"].sum()
    ejt = window(df, "ejt_min", years).groupby("line")["value"].mean()
    t = pd.DataFrame({
        "lch_m_per_year": lch / 1e6 / (years[1] - years[0] + 1),
        "share_pct": 100 * lch / lch["NETWORK"],
        "lch_per_1000_train_km": 1000 * lch / km,
        "pct_scheduled_km_run": 100 * km / sched,
        "avg_excess_journey_min": ejt,
    }).loc[LINES]
    return t


def causes(df: pd.DataFrame) -> pd.DataFrame:
    """LCH by grouped cause, line and year (the cause sheets, without their TOTAL rows)."""
    c = df[(df["metric"] == "lch_by_cause") & (df["category"] != "TOTAL")].copy()
    unknown = set(c["category"]) - set(CAUSE_GROUP)
    assert not unknown, f"cause codes with no group: {unknown}"
    c["cause"] = c["category"].map(CAUSE_GROUP)
    return c.groupby(["line", "fy_start", "cause"], as_index=False)["value"].sum()


def cause_shares(c: pd.DataFrame, line: str, years: tuple[int, int]) -> pd.Series:
    x = c[(c["line"] == line) & c["fy_start"].between(*years)].groupby("cause")["value"].sum()
    return (100 * x / x.sum()).sort_values(ascending=False)


def cause_hours(c: pd.DataFrame, line: str, years: tuple[int, int]) -> pd.Series:
    """Average lost customer hours per year (millions) by cause."""
    x = c[(c["line"] == line) & c["fy_start"].between(*years)].groupby("cause")["value"].sum()
    return (x / 1e6 / (years[1] - years[0] + 1)).sort_values(ascending=False)


def worst_periods(df: pd.DataFrame, n: int = 8) -> list[dict]:
    """The network's worst 4-week periods and the cause behind most of their LCH."""
    net = df[(df["metric"] == "lch") & (df["line"] == "NETWORK")]
    c = df[(df["metric"] == "lch_by_cause") & (df["line"] == "NETWORK") & (df["category"] != "TOTAL")]
    median = net["value"].median()
    out = []
    for r in net.nlargest(n, "value").itertuples():
        p = c[(c["fin_year"] == r.fin_year) & (c["period"] == r.period)]
        top = p.loc[p["value"].idxmax()]
        out.append({"fin_year": r.fin_year, "period": int(r.period), "lch_m": round(r.value / 1e6, 2),
                    "x_median": round(r.value / median, 1), "main_cause": top["category"],
                    "main_cause_share_pct": round(100 * top["value"] / p["value"].sum(), 1)})
    return out


def postscript_2019_20(net: pd.DataFrame) -> dict:
    """2019/20 vs 2018/19, periods 1-12 (period 13 of 2019/20 was hit by Covid).

    Uses TfL's second workbook, network level only. LCH there looks restated from 2016/17
    (see reports/verification.md), so the LCH change carries that caveat. '% of scheduled
    kilometres operated' is a simple count, not modelled, so it is a check that does not
    depend on the LCH method.
    """
    p = net[net["period"] <= 12]
    g = p.groupby("fin_year").agg(lch=("lch", "sum"), sched=("pct_scheduled_operated", "mean"),
                                  ejt=("ejt_min", "mean"), n=("lch", "count"))
    a, b = g.loc["2018/19"], g.loc["2019/20"]
    assert a["n"] == b["n"] == 12
    return {
        "lch_m_2018_19_p1_12": round(a["lch"] / 1e6, 1), "lch_m_2019_20_p1_12": round(b["lch"] / 1e6, 1),
        "lch_change_pct": round(100 * (b["lch"] / a["lch"] - 1), 1),
        "pct_scheduled_run_2018_19": round(100 * a["sched"], 2), "pct_scheduled_run_2019_20": round(100 * b["sched"], 2),
        "ejt_min_2018_19": round(a["ejt"], 2), "ejt_min_2019_20": round(b["ejt"], 2),
    }


def build(df: pd.DataFrame) -> dict:
    ann = annual_by_line(df)
    net = ann["NETWORK"]
    tab = line_table(df)
    tab_early = line_table(df, EARLY)
    c = causes(df)
    first, low_year, last = net.index.min(), net.idxmin(), net.index.max()

    # Within-line change: each line's last five years vs its first five.
    change = pd.DataFrame({
        "early_m_per_year": tab_early["lch_m_per_year"],
        "recent_m_per_year": tab["lch_m_per_year"],
    })
    change["change_pct"] = 100 * (change["recent_m_per_year"] / change["early_m_per_year"] - 1)

    by_line_cause = {}
    for line in LINES:
        s = cause_shares(c, line, RECENT)
        by_line_cause[line] = {k: round(v, 1) for k, v in s.items()}

    net_cause_year = (c[c["line"] == "NETWORK"].pivot_table(index="fy_start", columns="cause", values="value")
                      .fillna(0) / 1e6)

    return {
        "source": "TfL LU Performance Data Almanac (release 13 May 2019) via London Datastore, OGL v2.0",
        "years": [fy_label(y) for y in ann.index],
        "network_annual_lch_m": [round(v / 1e6, 2) for v in net],
        "headline": {
            "first_year": fy_label(first), "first_year_lch_m": round(net[first] / 1e6, 1),
            "lowest_year": fy_label(low_year), "lowest_year_lch_m": round(net[low_year] / 1e6, 1),
            "last_year": fy_label(last), "last_year_lch_m": round(net[last] / 1e6, 1),
            "fall_first_to_low_pct": round(100 * (net[low_year] / net[first] - 1), 1),
            "rise_low_to_last_pct": round(100 * (net[last] / net[low_year] - 1), 1),
        },
        "annual_lch_m_by_line": {l: [round(v / 1e6, 3) for v in ann[l]] for l in LINES},
        "recent_window": f"{fy_label(RECENT[0])} to {fy_label(RECENT[1])}",
        "early_window": f"{fy_label(EARLY[0])} to {fy_label(EARLY[1])}",
        "lines_recent": [{"line": l, **{k: round(float(v), 2) for k, v in r.items()}}
                         for l, r in tab.iterrows()],
        "line_change_early_to_recent": [{"line": l, **{k: round(float(v), 2) for k, v in r.items()}}
                                        for l, r in change.iterrows()],
        "network_causes_recent_pct": {k: round(v, 1) for k, v in cause_shares(c, "NETWORK", RECENT).items()},
        "network_causes_early_pct": {k: round(v, 1) for k, v in cause_shares(c, "NETWORK", EARLY).items()},
        "network_causes_recent_m_per_year": {k: round(v, 2) for k, v in cause_hours(c, "NETWORK", RECENT).items()},
        "network_causes_early_m_per_year": {k: round(v, 2) for k, v in cause_hours(c, "NETWORK", EARLY).items()},
        "network_cause_by_year_m": {k: [round(v, 3) for v in net_cause_year[k]] for k in net_cause_year.columns},
        "line_causes_recent_pct": by_line_cause,
        "line_cause_change_m_per_year": {
            line: {cause: {"early": round(float(H_early.get(cause, 0)), 3), "recent": round(float(H_recent.get(cause, 0)), 3)}
                   for cause in ("Train faults", "Signals", "Staff shortages", "Strikes", "Passengers and public")}
            for line, H_early, H_recent in ((l, cause_hours(c, l, EARLY), cause_hours(c, l, RECENT)) for l in LINES)},
        "worst_periods": worst_periods(df),
    }


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--almanac", type=Path, default=Path("data/history/almanac_long.csv"))
    ap.add_argument("--network", type=Path, default=Path("data/history/network_by_period.csv"))
    ap.add_argument("--out", type=Path, default=Path("docs/data/history.json"))
    args = ap.parse_args(argv)
    df = load(args.almanac)
    res = build(df)
    res["postscript_2019_20"] = postscript_2019_20(pd.read_csv(args.network))
    args.out.parent.mkdir(parents=True, exist_ok=True)
    args.out.write_text(json.dumps(res, indent=1))
    h = res["headline"]
    print(f"Network LCH {h['first_year']} {h['first_year_lch_m']}m -> low {h['lowest_year']} "
          f"{h['lowest_year_lch_m']}m -> {h['last_year']} {h['last_year_lch_m']}m  -> {args.out}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
