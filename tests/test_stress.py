"""Stress inputs found to break or mislead the app on Dec 24, 2026. Each must now be handled."""
import io
import time
from pathlib import Path

import numpy as np
import pandas as pd
import pytest

from valueos import pipeline as PL
from valueos import report as R

CASE = Path(__file__).resolve().parent.parent / "evals" / "cases" / "01_clean_baseline"
HEADER = "txn_id,date,vendor,amount,currency,department,type\n"


def table(text: str) -> pd.DataFrame:
    df, problem = PL.read_table(text.encode(), "file.csv")
    assert not problem, problem
    return df


def run(transactions=None, apps=None, benefits=None, fx=None):
    files = {n: (CASE / f"{n}.csv").read_text() for n in ("transactions", "apps", "benefits", "fx")}
    for name, text in (("transactions", transactions), ("apps", apps), ("benefits", benefits), ("fx", fx)):
        if text is not None:
            files[name] = text
    d = {k: table(v) for k, v in files.items()}
    ws = PL.run_workspace(d["transactions"], d["apps"], d["benefits"], d["fx"], "2026-10-31")
    if ws.ok:
        R.build_report_html("x", "y", ["verified"], ["line"], ws.rollup, ws.opportunities)
        for df in (ws.ledger, ws.rollup, ws.opportunities, ws.issues):
            R.safe_csv(df)
    return ws


def issues(ws):
    return ws.issues["issue"].value_counts().to_dict()


def test_infinite_amount_is_a_bad_amount_not_a_crash():
    ws = run(transactions=HEADER + "T1,2026-01-15,Slack,inf,USD,IT,recurring\n")
    assert issues(ws) == {"Bad amount": 1} and float(ws.totals["cost_all"]) == 0


def test_dates_with_times_and_time_zones_mix_in_one_column():
    ws = run(transactions=HEADER + "T1,2026-01-15 13:45:00,Slack,100,USD,IT,recurring\n"
                                    "T2,2026-01-16T08:00:00Z,Slack,100,USD,IT,recurring\n")
    assert issues(ws) == {} and float(ws.totals["cost_all"]) == 200


def test_accounting_negative_is_read_as_negative():
    ws = run(transactions=HEADER + 'T1,2026-01-15,Slack,"(1,200.00)",USD,IT,refund\n'
                                    "T2,2026-01-16,Slack,500,USD,IT,recurring\n")
    assert issues(ws) == {} and float(ws.totals["cost_all"]) == -700


def test_header_case_and_spaces_are_tidied():
    ws = run(transactions=" TXN_ID , Date ,Vendor,Amount,Currency,Department,Type\nT1,2026-01-15,Slack,100,USD,IT,recurring\n")
    assert ws.ok and float(ws.totals["cost_all"]) == 100


def test_same_app_twice_in_different_case_is_stopped():
    apps = (CASE / "apps.csv").read_text() + "slack,Slack Technologies,Messaging,IT,5,5,2027-06-30,60\n"
    assert run(apps=apps).problems == ["Apps file lists Slack more than once. Keep one row per app."]


def test_app_row_with_no_name_is_stopped():
    apps = (CASE / "apps.csv").read_text() + ",Blank Vendor,Misc,IT,5,5,2027-06-30,60\n"
    assert run(apps=apps).problems == ["Apps file has 1 row(s) with no app name."]


@pytest.mark.parametrize("encoding", ["utf-8", "utf-8-sig", "utf-16", "cp1252"])
def test_excel_and_unicode_exports_are_read(encoding):
    text = HEADER + "T1,2026-01-15,Café Software,100,USD,IT,recurring\n"
    df, problem = PL.read_table(text.encode(encoding), "spend.csv")
    assert not problem and df["vendor"][0] == "Café Software"


def test_empty_and_broken_files_give_plain_reasons():
    assert PL.read_table(b"", "spend.csv") == (None, "spend.csv is empty.")
    df, problem = PL.read_table(b"not a spreadsheet", "spend.xlsx")
    assert df is None and problem.startswith("Could not read spend.xlsx")


@pytest.mark.parametrize("line", [
    "T1,2026-01-15,Slack,1000000000000000000,USD,IT,recurring",
    "T1,2026-01-15,Slack 🚀" + "x" * 50_000 + ",100,USD,IT,recurring",
    'T1,2026-01-15,"Slack\nTechnologies",100,USD,IT,recurring',
    "T1,2026-01-15,<script>alert(1)</script>,=cmd|' /C calc'!A0,USD,@IT,recurring",
])
def test_extreme_rows_do_not_crash(line):
    assert run(transactions=HEADER + line + "\n").ok


def test_huge_and_hostile_claims_do_not_crash():
    benefits = (CASE / "benefits.csv").read_text() + "C2,Slack,productivity,1e300,measured,approved,IT,x,\n" \
                                                     "C3,Slack,productivity,inf,measured,approved,IT,x,\n"
    assert run(benefits=benefits).ok


def test_repeated_runs_give_identical_answers():
    first = run()
    for _ in range(5):
        again = run()
        assert again.totals == first.totals and again.reconciliation == first.reconciliation


def test_one_million_messy_rows_in_time():
    rng = np.random.default_rng(3)
    n = 1_000_000
    apps = pd.DataFrame([dict(app=f"App{i}", vendor=f"Vendor{i}", category=f"C{i % 30}", owner="IT",
                              purchased_seats=100, active_users_30d=50, renewal_date="2027-03-01", notice_days=60)
                         for i in range(500)])
    days = pd.Timestamp("2025-11-01") + pd.to_timedelta(rng.integers(0, 365, n), unit="D")
    txn = pd.DataFrame(dict(txn_id=np.arange(n).astype(str), date=days.strftime("%m/%d/%Y"),
                            vendor=rng.choice([f"VENDOR{i} LLC" for i in range(600)], n),
                            amount=[f"${x:,.2f}" for x in rng.uniform(1, 9999, n)],
                            currency="usd", department="IT", type="Recurring"))
    t0 = time.perf_counter()
    ws = PL.run_workspace(txn, apps, None, pd.DataFrame(dict(currency=["USD"], usd_per_unit=[1.0])), "2026-10-31")
    assert ws.ok and ws.reconciliation["rows"] == n
    assert time.perf_counter() - t0 < 60
