"""Tests for the historical (almanac) part of the project."""
import sys
from pathlib import Path

import openpyxl
import pandas as pd
import pytest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))
import analyse_history as H  # noqa: E402
import extract_history as X  # noqa: E402


def test_read_blocks_skips_summary_and_reads_periods():
    """A miniature almanac sheet: summary block (a year in every column), then two per-period blocks."""
    wb = openpyxl.Workbook()
    ws = wb.active
    ws.append(["Average per period"])
    ws.append(["Lost Customer Hours", "2004/05", "2005/06"] + [None] * 11)
    ws.append(["Bakerloo", 999, 999] + [None] * 11)
    ws.append([None] + list(range(1, 14)))
    ws.append(["Lost Customer Hours", "2003/04"] + [None] * 12)
    ws.append(["Bakerloo"] + [float(p) for p in range(1, 14)])
    ws.append(["NETWORK"] + [10.0 * p for p in range(1, 14)])
    ws.append(["Lost Customer Hours", "2004/05"] + [None] * 12)
    ws.append(["Bakerloo", 5.0, "Data by line not available"] + [None] * 11)
    rows = pd.DataFrame(X.read_blocks(ws))
    assert 999 not in rows["value"].tolist()                       # summary block ignored
    b03 = rows[(rows.series == "Bakerloo") & (rows.fin_year == "2003/04")]
    assert b03["value"].tolist() == [float(p) for p in range(1, 14)]
    b04 = rows[(rows.fin_year == "2004/05")].dropna(subset=["value"])
    assert b04["value"].tolist() == [5.0]                           # text and blanks become missing


def test_tidy_drops_2019_20_and_zero_km():
    df = pd.DataFrame([
        {"metric": "lch", "line": "Central", "category": "", "fin_year": "2019/20", "period": 1, "value": 5.0},
        {"metric": "operated_km", "line": "Central", "category": "", "fin_year": "2018/19", "period": 2, "value": 0.0},
        {"metric": "lch", "line": "Central", "category": "", "fin_year": "2018/19", "period": 1, "value": None},
        {"metric": "lch", "line": "Central", "category": "", "fin_year": "2018/19", "period": 1, "value": 7.0},
    ])
    out = X.tidy(df)
    assert out["value"].tolist() == [7.0] and out["fy_start"].tolist() == [2018]


@pytest.fixture(scope="module")
def almanac():
    path = ROOT / "data" / "history" / "almanac_long.csv"
    if not path.exists():
        pytest.skip("run scripts/extract_history.py first")
    return H.load(path)


def test_every_cause_code_has_a_group(almanac):
    c = H.causes(almanac)  # asserts inside if a code is unmapped
    assert set(c["cause"]) <= set(H.CAUSE_GROUP.values())


def test_sixteen_complete_years_and_ten_lines(almanac):
    ann = H.annual_by_line(almanac)
    assert list(ann.index) == list(range(2003, 2019))
    assert set(H.LINES) <= set(ann.columns)


def test_line_table_shares_add_to_100(almanac):
    t = H.line_table(almanac)
    assert abs(t["share_pct"].sum() - 100) < 1e-6
    assert (t["pct_scheduled_km_run"].between(85, 100)).all()


def test_build_headline_is_consistent(almanac):
    res = H.build(almanac)
    v = res["network_annual_lch_m"]
    hd = res["headline"]
    assert len(v) == len(res["years"]) == 16
    assert hd["lowest_year_lch_m"] == round(min(v), 1)
    assert res["worst_periods"][0]["lch_m"] >= res["worst_periods"][-1]["lch_m"]
