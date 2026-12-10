"""Pull the per-period tables I need out of TfL's LU Performance Data Almanac.

The almanac is a 57-sheet Excel workbook built for printing, not for analysis.
Each sheet stacks one block per financial year:

    Lost Customer Hours | 2010/11 |      |  ...     <- block header (year in column B)
    Bakerloo            | P1      | P2   |  ... P13
    Central             | ...
    ...
    NETWORK             | ...

This script finds every block, reads its rows and writes one long, tidy CSV:
    metric, series, fin_year, period, value

Source: London Datastore, "London Underground Performance Reports" (TfL, OGL v2.0).
Almanac release 13/05/2019, covering 2003/04 period 1 to 2019/20 period 1.
"""
from __future__ import annotations

import argparse
import re
from pathlib import Path

import openpyxl
import pandas as pd

ALMANAC_URL = ("https://data.london.gov.uk/download/em8qy/efe9e831-955e-4e00-82d8-a7b664b874c2/"
               "lu-performance-data.xlsx")
KEY_TRENDS_URL = ("https://data.london.gov.uk/download/em8qy/c3ecab2b-5acf-4124-8dd5-fb4ae7c016e5/"
                  "tfl-tube-performance.xlsx")

# sheet name -> metric name in the output
LINE_SHEETS = {
    "LCH by Line": "lch",
    "Operated KMs": "operated_km",
    "Scheduled kilometres": "scheduled_km",
    "Excess Journey Time": "ejt_min",
}
CATEGORY_SHEETS = {  # LCH by cause: network and one sheet per line
    "LCH by Category": "NETWORK",
    "Bak LCH by Category": "Bakerloo",
    "Cen LCH by Category": "Central",
    "Cir H LCH by Category": "Circle + H&C",
    "DIS LCH by Category": "District",
    "JUB LCH by Category": "Jubilee",
    "MET LCH by Category": "Metropolitan",
    "NOR LCH by Category": "Northern",
    "PICC LCH by Category": "Piccadilly",
    "Vic LCH by Category": "Victoria",
    "W C LCH by Category": "Waterloo & City",
}
# The almanac spells some lines differently on different sheets.
LINE_NAMES = {"Circle & Ham": "Circle + H&C", "Circle + H&C": "Circle + H&C",
              "Waterloo and City": "Waterloo & City", "Network": "NETWORK", "TOTAL": "NETWORK",
              "TOTAL ALL LINES": "NETWORK"}
YEAR = re.compile(r"^\d{4}/\d{2}$")


def clean_number(v):
    if isinstance(v, (int, float)):
        return float(v)
    return None  # blanks and notes like "Data by line not available"


def read_blocks(ws) -> list[dict]:
    """Return rows of every per-period block in a sheet (skips the summary block at the top,
    whose header has a year in every column)."""
    out, year = [], None
    for row in ws.iter_rows(values_only=True):
        label, *vals = row[:14]
        is_header = isinstance(vals[0], str) and YEAR.match(vals[0])
        if is_header:
            # A per-period block header has the year in column B only.
            year = vals[0] if vals[1] is None else None
            continue
        if label is None or year is None:
            continue
        name = str(label).strip()
        for p, v in enumerate(vals[:13], start=1):
            out.append({"series": name, "fin_year": year, "period": p, "value": clean_number(v)})
    return out


def extract(path: Path) -> pd.DataFrame:
    wb = openpyxl.load_workbook(path, read_only=True, data_only=True)
    frames = []
    for sheet, metric in LINE_SHEETS.items():
        df = pd.DataFrame(read_blocks(wb[sheet]))
        df["series"] = df["series"].replace(LINE_NAMES)
        df.insert(0, "metric", metric)
        df.insert(1, "line", df.pop("series"))
        df["category"] = ""
        frames.append(df)
    for sheet, line in CATEGORY_SHEETS.items():
        df = pd.DataFrame(read_blocks(wb[sheet]))
        df = df.rename(columns={"series": "category"})
        df.insert(0, "metric", "lch_by_cause")
        df.insert(1, "line", line)
        df["category"] = df["category"].replace({"NETWORK": "TOTAL", "Total": "TOTAL"})
        frames.append(df)
    out = pd.concat(frames, ignore_index=True)[["metric", "line", "category", "fin_year", "period", "value"]]
    return out


def tidy(df: pd.DataFrame) -> pd.DataFrame:
    """Drop the empty tail of the almanac and periods that are not real data.

    * Rows with no number (blank cells, text notes) go.
    * 2019/20 is dropped: the almanac only has period 1 of it, and TfL changed the LCH
      method in 2019, so 2019/20 LCH is not comparable with earlier years.
    * Kilometre sheets use 0 for periods not yet run; a line never runs 0 km in a period.
    """
    df = df.dropna(subset=["value"])
    df = df[df["fin_year"] != "2019/20"]
    km = df["metric"].isin(["operated_km", "scheduled_km"])
    df = df[~(km & (df["value"] <= 0))]
    df = df.copy()
    df["fy_start"] = df["fin_year"].str[:4].astype(int)
    return df.reset_index(drop=True)


def key_trends(path: Path) -> pd.DataFrame:
    """Network totals per period, May 2011 - Mar 2020, from TfL's key trends workbook."""
    wb = openpyxl.load_workbook(path, read_only=True, data_only=True)
    rows = list(wb["Key trends"].iter_rows(values_only=True))
    head = rows[0]
    recs = []
    for r in rows[1:]:
        if not (isinstance(r[0], str) and re.match(r"^\d{2}_\d{2}/\d{2}$", r[0])):
            continue
        recs.append({
            "fin_year": "20" + r[0][3:],
            "period": int(r[1]), "days": int(r[2]),  # the date columns are inconsistent, so not used
            "lch": clean_number(r[5]), "operated_km": clean_number(r[6]),
            "pct_scheduled_operated": clean_number(r[7]), "ejt_min": clean_number(r[8]),
        })
    assert head[5].startswith("Number of Lost Customer Hours"), head
    return pd.DataFrame(recs)


def lch_sheet(path: Path) -> pd.DataFrame:
    """Network LCH per period 2003/04 - 2019/20 from the 'Lost customer hours' sheet."""
    wb = openpyxl.load_workbook(path, read_only=True, data_only=True)
    recs = []
    for r in list(wb["Lost customer hours"].iter_rows(values_only=True))[1:]:
        for p, v in enumerate(r[1:14], start=1):
            recs.append({"fin_year": r[0], "period": p, "lch": clean_number(v)})
    return pd.DataFrame(recs)


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--almanac", type=Path, default=Path("data/raw/lu-performance-data.xlsx"))
    ap.add_argument("--key-trends", type=Path, default=Path("data/raw/tfl-tube-performance.xlsx"))
    ap.add_argument("--out", type=Path, default=Path("data/history"))
    ap.add_argument("--download", action="store_true", help="download the two workbooks first")
    args = ap.parse_args(argv)

    if args.download:
        import requests
        for url, dest in [(ALMANAC_URL, args.almanac), (KEY_TRENDS_URL, args.key_trends)]:
            dest.parent.mkdir(parents=True, exist_ok=True)
            r = requests.get(url, timeout=60)
            r.raise_for_status()
            dest.write_bytes(r.content)

    args.out.mkdir(parents=True, exist_ok=True)
    alm = tidy(extract(args.almanac))
    alm.to_csv(args.out / "almanac_long.csv", index=False)
    kt = key_trends(args.key_trends)
    net = lch_sheet(args.key_trends).merge(kt.drop(columns="lch"), on=["fin_year", "period"], how="left")
    net.to_csv(args.out / "network_by_period.csv", index=False)
    print(f"almanac: {len(alm):,} rows, {alm['fin_year'].min()} to {alm['fin_year'].max()} -> {args.out}")
    print(f"network: {net['lch'].notna().sum()} periods with LCH")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
