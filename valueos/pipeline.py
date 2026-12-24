"""One call from raw tables to every number the app shows.

The Streamlit app and the eval runner both go through run_workspace, so an eval
checks the exact path a user's upload takes.
"""
from __future__ import annotations

from dataclasses import dataclass

import pandas as pd

from . import portfolio as P

DEFAULT_CLASSES = ("verified", "measured", "estimated")
DEFAULT_UTIL_FLOOR = 80.0
DEFAULT_RENEWAL_WINDOW_DAYS = 120
READ_CSV_KW = dict(sep=None, engine="python", encoding="utf-8-sig")


@dataclass
class Workspace:
    problems: list[str]
    apps: pd.DataFrame | None = None
    ledger: pd.DataFrame | None = None
    issues: pd.DataFrame | None = None
    rollup: pd.DataFrame | None = None
    claims_checked: pd.DataFrame | None = None
    totals: dict | None = None
    opportunities: pd.DataFrame | None = None
    reconciliation: dict | None = None
    unreadable_seats: list[str] | None = None
    unreported_active: list[str] | None = None

    @property
    def ok(self) -> bool:
        return not self.problems


def validate_all(txn, apps, claims, fx_df) -> list[str]:
    problems: list[str] = []
    problems += P.validate(txn, P.TXN_COLS, "Spend file")
    problems += P.validate(apps, P.APP_COLS, "Apps file")
    if claims is not None and (not claims.empty or set(P.CLAIM_COLS) - set(claims.columns)):
        problems += P.validate(claims, P.CLAIM_COLS, "Value file")
    problems += P.validate(fx_df, ["currency", "usd_per_unit"], "FX file")
    return problems


def clean_apps(apps: pd.DataFrame) -> tuple[pd.DataFrame, list[str], list[str]]:
    a = apps.copy()
    a["app"] = a["app"].astype(str).str.strip()
    a["purchased_seats"] = pd.to_numeric(a["purchased_seats"], errors="coerce")
    unreadable = a.loc[a["purchased_seats"].isna(), "app"].tolist()
    a["purchased_seats"] = a["purchased_seats"].fillna(0).astype(int)
    a["active_users_30d"] = pd.to_numeric(a["active_users_30d"], errors="coerce")  # blank stays unknown, not 0
    unreported = a.loc[a["active_users_30d"].isna(), "app"].tolist()
    return a, unreadable, unreported


def fx_table(fx_df: pd.DataFrame) -> dict[str, float]:
    rates = {}
    for _, r in fx_df.iterrows():
        rate = pd.to_numeric(r["usd_per_unit"], errors="coerce")
        if pd.notna(rate) and rate > 0:
            rates[str(r["currency"]).strip().upper()] = float(rate)
    return rates


def run_workspace(txn, apps, claims, fx_df, as_of, classes=DEFAULT_CLASSES,
                  util_floor: float = DEFAULT_UTIL_FLOOR,
                  renewal_window_days: int = DEFAULT_RENEWAL_WINDOW_DAYS,
                  overrides: dict | None = None) -> Workspace:
    if claims is None:
        claims = pd.DataFrame(columns=P.CLAIM_COLS)
    problems = validate_all(txn, apps, claims, fx_df)
    if problems:
        return Workspace(problems=problems)
    a, unreadable, unreported = clean_apps(apps)
    ledger, issues = P.prepare_transactions(txn, a, fx_table(fx_df), overrides)
    as_of_ts = pd.Timestamp(as_of)
    roll = P.app_rollup(ledger, a, claims, as_of_ts, classes)
    checked = P.eligible_claims(claims, a["app"], classes) if not claims.empty else None
    return Workspace(
        problems=[], apps=a, ledger=ledger, issues=issues, rollup=roll, claims_checked=checked,
        totals=P.portfolio_totals(roll),
        opportunities=P.opportunities(roll, as_of_ts, util_floor=util_floor,
                                      renewal_window_days=renewal_window_days),
        reconciliation=P.reconciliation_summary(ledger),
        unreadable_seats=unreadable, unreported_active=unreported,
    )
