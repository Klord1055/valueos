"""Hard gates: the eval suite, its controls and a large file must all hold, or the build fails."""
import sys
import time
from pathlib import Path

import numpy as np
import pandas as pd
import pytest

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "evals"))
import run_evals as EV

from valueos import pipeline as PL

LARGE_ROWS = 200_000
LARGE_FILE_SECONDS = 30


@pytest.mark.parametrize("case", EV.case_dirs(), ids=lambda p: p.name)
def test_known_answer_case(case):
    r = EV.run_case(case)
    failures = [f"{n}: {d}" for n, ok, d in r.checks if not ok]
    assert r.ok, "\n".join(failures)


def test_swapped_answers_fail():
    vacuous = [r.case for r in EV.run_swaps() if r.ok]
    assert not vacuous, f"these cases pass with another case's answers: {vacuous}"


@pytest.mark.parametrize("mutant", list(EV.MUTANTS))
def test_planted_bug_is_caught(mutant):
    with EV.planted(mutant):
        assert any(not r.ok for r in EV.run_suite()), f"no case caught: {mutant}"


def test_every_answer_is_sensitive_to_a_one_percent_error():
    assert not EV.run_perturbations()


def test_suite_is_deterministic():
    assert EV.fingerprint(EV.run_suite()) == EV.fingerprint(EV.run_suite())


def test_large_spend_file_runs_in_time():
    rng = np.random.default_rng(7)
    vendors = [f"Vendor{i} Inc" for i in range(400)]
    apps = pd.DataFrame([dict(app=f"App{i}", vendor=f"Vendor{i}", category=f"Cat{i % 40}", owner="IT",
                              purchased_seats=100, active_users_30d=60, renewal_date="2027-03-01", notice_days=60)
                         for i in range(300)])
    days = pd.Timestamp("2025-11-01") + pd.to_timedelta(rng.integers(0, 365, LARGE_ROWS), unit="D")
    txn = pd.DataFrame(dict(txn_id=[f"T{i}" for i in range(LARGE_ROWS)], date=days.strftime("%Y-%m-%d"),
                            vendor=rng.choice(vendors, LARGE_ROWS), amount=rng.integers(1, 5000, LARGE_ROWS),
                            currency="USD", department="IT", type="recurring"))
    fx = pd.DataFrame(dict(currency=["USD"], usd_per_unit=[1.0]))
    t0 = time.perf_counter()
    ws = PL.run_workspace(txn, apps, None, fx, "2026-10-31")
    elapsed = time.perf_counter() - t0
    assert ws.ok and ws.reconciliation["rows"] == LARGE_ROWS
    assert elapsed < LARGE_FILE_SECONDS, f"{LARGE_ROWS} rows took {elapsed:.1f}s"
