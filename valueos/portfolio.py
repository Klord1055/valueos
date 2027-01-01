"""Import, mapping, reconciliation, per app rollups and opportunities.

Everything here works on plain pandas DataFrames so the same code runs on the
synthetic sample workspace or on a user's own CSV files.
"""
from __future__ import annotations

import re
import warnings
from decimal import Decimal

import numpy as np
import pandas as pd

from .engine import D, Result, cost_per_active_user, roi, utilization

TXN_COLS = ["txn_id", "date", "vendor", "amount", "currency", "department", "type"]
APP_COLS = ["app", "vendor", "category", "owner", "purchased_seats", "active_users_30d",
            "renewal_date", "notice_days"]
CLAIM_COLS = ["claim_id", "app", "benefit_type", "annual_amount", "evidence_class", "status",
              "owner", "source", "overlap_group"]
TXN_TYPES = {"recurring", "one_time", "refund", "credit"}
EVIDENCE = ("verified", "measured", "estimated", "projected")
BENEFIT_TYPES = {"cash_savings", "avoided_cost", "productivity", "incremental_profit", "risk_reduction"}


# ---------- validation ----------

def validate(df: pd.DataFrame, required: list[str], name: str) -> list[str]:
    """Plain English problems with an uploaded table. Empty list means it can be used."""
    if df is None:
        return [f"{name} could not be read."]
    if not df.columns.is_unique:
        return [f"{name} has duplicate column names after normalization. Rename repeated columns."]
    missing = [c for c in required if c not in df.columns]
    if missing:
        return [f"{name} is missing column(s): {', '.join(missing)}."]
    if df.empty:
        return [f"{name} has no rows."]
    if name == "Apps file":
        names = df["app"].fillna("").astype(str).str.strip()
        if (names == "").any():
            return [f"Apps file has {int((names == '').sum())} row(s) with no app name."]
        first: dict[str, str] = {}
        counts: dict[str, int] = {}
        for n in names:
            first.setdefault(n.casefold(), n)
            counts[n.casefold()] = counts.get(n.casefold(), 0) + 1
        d = sorted(first[k] for k, c in counts.items() if c > 1)
        if d:
            return [f"Apps file lists {', '.join(d)} more than once. Keep one row per app."]
    return []


def normalize_name(s: str) -> str:
    """Lowercase, strip punctuation and legal suffixes, so 'ZOOM VIDEO COMMUNICATIONS INC.' matches 'zoom'."""
    if pd.isna(s):
        return ""
    s = re.sub(r"[^a-z0-9 ]", " ", str(s).lower())
    s = re.sub(r"\b(inc|llc|ltd|corp|corporation|co|com|communications|technologies|software|plc|gmbh)\b", " ", s)
    return re.sub(r"\s+", " ", s).strip()


AMBIGUOUS = "__ambiguous__"


def build_vendor_map(apps: pd.DataFrame, overrides: dict | None = None) -> dict:
    """normalized vendor or app name -> app. A vendor shared by two apps maps to AMBIGUOUS, so its
    charges are never silently given to one of them. App names win over vendors. Overrides are kept
    for callers that want one map; prepare_transactions applies them as exact matches only."""
    by_vendor: dict[str, set] = {}
    for _, r in apps.iterrows():
        key = normalize_name(r["vendor"])
        if key:
            by_vendor.setdefault(key, set()).add(r["app"])
    m = {k: (next(iter(v)) if len(v) == 1 else AMBIGUOUS) for k, v in by_vendor.items()}
    aliases = {}
    for app in apps["app"]:
        key = normalize_name(app)
        if key:
            aliases[key] = app if key not in aliases or aliases[key] == app else AMBIGUOUS
    m.update(aliases)
    for k, v in (overrides or {}).items():
        m[normalize_name(k)] = v
    return m


def match_vendor(raw: str, vmap: dict) -> str | None:
    """App for a raw vendor string, AMBIGUOUS when it could be more than one app, else None.
    A longer key that the vendor string contains wins ('microsoft teams' beats 'microsoft'). A vendor
    string that is only the start of several keys ('microsoft' for 'microsoft teams' and
    'microsoft 365') is ambiguous."""
    n = normalize_name(raw)
    if not n:
        return None
    if n in vmap:
        return vmap[n]
    contained = sorted(((k, a) for k, a in vmap.items() if k and (k in n.split() or n.startswith(k + " "))),
                       key=lambda kv: -len(kv[0]))
    if contained:
        return contained[0][1]
    extends = {a for k, a in vmap.items() if k.startswith(n + " ")} if n else set()
    if len(extends) == 1:
        return extends.pop()
    return AMBIGUOUS if extends else None


# ---------- reconciliation ----------

def prepare_transactions(txns: pd.DataFrame, apps: pd.DataFrame, fx: dict, overrides: dict | None = None):
    """Returns (clean ledger, issues table). Original rows are never altered; we add columns."""
    # Row labels may repeat when source tables are concatenated.
    t = txns.reset_index(drop=True).copy()
    raw_dates = t["date"]
    t["date"] = parse_dates(raw_dates)
    t["amount"] = parse_money(t["amount"])
    t["currency"] = t["currency"].fillna("USD").str.upper().str.strip()
    t["type"] = t["type"].fillna("recurring").str.lower().str.strip()
    vmap = build_vendor_map(apps)
    exact = {normalize_name(k): v for k, v in (overrides or {}).items()}
    vendors = t["vendor"].fillna("").astype(str)
    lookup = {v: exact.get(normalize_name(v)) or match_vendor(v, vmap) for v in vendors.unique() if normalize_name(v)}
    t["app"] = vendors.map(lookup)
    ambiguous = t["app"] == AMBIGUOUS
    t.loc[ambiguous, "app"] = None
    t["fx_rate"] = t["currency"].map(lambda c: fx.get(c))
    t["amount_usd"] = t["amount"] * t["fx_rate"]
    # refunds and credits reduce cost whatever sign they were entered with
    neg = t["type"].isin(["refund", "credit"])
    t.loc[neg, "amount_usd"] = -t.loc[neg, "amount_usd"].abs()

    issues = []

    def add(rows, kind, detail, fix):
        for _, r in rows.iterrows():
            issues.append({"txn_id": r["txn_id"], "issue": kind, "detail": detail(r), "how to fix": fix})

    add(t[ambiguous_day_month(raw_dates) & t["date"].notna()], "Ambiguous date",
        lambda r: f"read as {r['date']:%B %d, %Y} (month first)", "Use YYYY-MM-DD dates to remove the doubt")
    add(t[t["date"].isna()], "Bad date", lambda r: f"'{raw_dates.loc[r.name]}' is not a date", "Fix the date in the file")
    add(t[t["amount"].isna()], "Bad amount", lambda r: "amount is blank or not a number", "Fix the amount")
    add(t[t["fx_rate"].isna() & t["amount"].notna()], "Unknown currency",
        lambda r: f"{r['currency']} has no exchange rate", "Add a rate in the FX table")
    add(t[ambiguous], "Ambiguous vendor",
        lambda r: f"'{r['vendor']}' is the vendor of more than one app",
        "Map it to one app in Data > Vendor mapping")
    add(t[t["app"].isna() & ~ambiguous], "Unmatched vendor", lambda r: f"'{r['vendor']}' did not match any app",
        "Map it to an app in Data > Vendor mapping")
    add(t[~t["type"].isin(TXN_TYPES)], "Unknown type", lambda r: f"type '{r['type']}'",
        "Use recurring, one_time, refund or credit")
    add(t[(t["amount"] < 0) & ~neg], "Negative charge", lambda r: f"{r['amount']} on a {r['type']} line",
        "Mark it as a refund or credit")
    add(t[t["department"].isna() | (t["department"].astype(str).str.strip() == "")], "No department",
        lambda r: "department is blank", "Shows as Unallocated until filled")
    dup_key = ["vendor", "amount", "currency", "date", "type"]
    dups = t[t.duplicated(dup_key, keep="first") & t["date"].notna()]
    add(dups, "Possible duplicate", lambda r: "same vendor, amount, currency, date and type as an earlier line",
        "Excluded from totals; confirm with AP")

    t["excluded"] = t.index.isin(dups.index) | t["amount_usd"].isna() | t["date"].isna()
    t["department"] = t["department"].fillna("Unallocated").replace("", "Unallocated")
    t.index = txns.index
    return t, pd.DataFrame(issues, columns=["txn_id", "issue", "detail", "how to fix"])


def reconciliation_summary(t: pd.DataFrame) -> dict:
    used = t[~t["excluded"]]
    return {
        "rows": len(t),
        "matched": int(used["app"].notna().sum()),
        "unmatched": int(used["app"].isna().sum()),
        "excluded": int(t["excluded"].sum()),
        "unmatched_usd": float(used.loc[used["app"].isna(), "amount_usd"].sum()),
        "total_usd": float(used["amount_usd"].sum()),
    }


# ---------- benefits ----------

def clean_text(s: pd.Series) -> pd.Series:
    return s.fillna("").astype(str).str.strip().str.lower()


SLASH_DATE = r"^\s*(\d{1,2})/(\d{1,2})/(\d{2,4})\s*$"


def slash_order(s: pd.Series) -> str | None:
    """'day' or 'month' when the file's slash dates show which part comes first, else None.
    13/02/2026 shows day first; 02/13/2026 shows month first; a file with both shows neither."""
    parts = s.astype("string").str.extract(SLASH_DATE)
    first, second = pd.to_numeric(parts[0]), pd.to_numeric(parts[1])
    day_first, month_first = bool((first > 12).any()), bool((second > 12).any())
    if day_first != month_first:
        return "day" if day_first else "month"
    return None


def parse_dates(s: pd.Series) -> pd.Series:
    """ISO dates first; every other row is read on its own, so one export with mixed formats or stray
    spaces does not turn most rows into bad dates. Slash dates follow the order the file itself shows,
    and month first when the file does not show one."""
    text = s.astype("string").str.strip()
    out = pd.to_datetime(text, errors="coerce", format="%Y-%m-%d")
    rest = out.isna() & text.notna() & (text != "")
    if rest.any():
        dayfirst = slash_order(text) == "day"
        with warnings.catch_warnings():
            warnings.simplefilter("ignore", UserWarning)
            read = {v: naive(pd.to_datetime(v, errors="coerce", dayfirst=dayfirst)) for v in text[rest].unique()}
        out.loc[rest] = text[rest].map(read)
    return out


def naive(ts):
    """A time zone stamp such as 2026-01-16T08:00:00Z becomes a plain date and time, so one column can mix them."""
    if ts is pd.NaT or ts is None or pd.isna(ts):
        return pd.NaT
    return ts.tz_convert(None) if ts.tzinfo is not None else ts


def ambiguous_day_month(s: pd.Series) -> pd.Series:
    """True where a slash date could be read either way, such as 02/03/2026, and the file does not show
    which part comes first."""
    parts = s.astype("string").str.extract(SLASH_DATE)
    first, second = pd.to_numeric(parts[0]), pd.to_numeric(parts[1])
    could_be_either = ((first <= 12) & (second <= 12) & (first != second)).fillna(False).astype(bool)
    return could_be_either & (slash_order(s) is None)


def parse_money(s: pd.Series) -> pd.Series:
    """'$1,200.00' -> 1200; accounting style '(1,200.00)' -> -1200. Text, blanks and infinities -> NaN."""
    text = s.astype(str).str.replace(r"[$,\s]", "", regex=True)
    negative = text.str.fullmatch(r"\(.*\)")
    value = pd.to_numeric(text.str.strip("()"), errors="coerce")
    value = value.where(~negative, -value.abs())
    return value.where(np.isfinite(value))


def eligible_claims(claims: pd.DataFrame, known_apps=None, classes=None) -> pd.DataFrame:
    """Approved, non projected claims; overlapping claims count once (largest kept).
    A claim whose amount is missing, or whose app is not in the apps file, is never counted."""
    c = claims.copy()
    c["app"] = c["app"].fillna("").astype(str).str.strip()
    c["status"] = clean_text(c["status"])
    c["evidence_class"] = clean_text(c["evidence_class"])
    c["benefit_type"] = clean_text(c["benefit_type"])
    c["annual_amount"] = parse_money(c["annual_amount"])
    c["counted"] = (c["status"] == "approved") & (c["evidence_class"] != "projected")
    c["note"] = ""
    c.loc[c["status"] != "approved", "note"] = "Not approved yet"
    c.loc[c["evidence_class"] == "projected", "note"] = "Projection, kept out of ROI"
    bad_class = ~c["evidence_class"].isin(EVIDENCE)
    c.loc[bad_class, ["counted", "note"]] = [False, "Unknown evidence class"]
    bad_amt = c["annual_amount"].isna()
    c.loc[bad_amt, ["counted", "note"]] = [False, "Amount missing or not a number"]
    negative = c["annual_amount"] < 0
    c.loc[negative, ["counted", "note"]] = [False, "Negative amount; a value claim cannot be below zero"]
    if classes is not None:
        off = c["counted"] & ~c["evidence_class"].isin([x.lower() for x in classes])
        c.loc[off, ["counted", "note"]] = [False, "Evidence class switched off in the left panel"]
    if known_apps is not None:
        unknown = ~c["app"].isin(set(known_apps))
        c.loc[unknown, ["counted", "note"]] = [False, "App is not in the apps file"]
    c["annual_amount"] = c["annual_amount"].fillna(0)
    grp = c["overlap_group"].fillna("").astype(str).str.strip()
    for g in grp[grp != ""].unique():
        idx = c.index[(grp == g) & c["counted"]]
        if len(idx) > 1:
            keep = c.loc[idx, "annual_amount"].idxmax()
            drop = [i for i in idx if i != keep]
            c.loc[drop, "counted"] = False
            c.loc[drop, "note"] = f"Overlaps claim {c.loc[keep, 'claim_id']}; counted once"
    return c


# ---------- rollups ----------

def app_rollup(t: pd.DataFrame, apps: pd.DataFrame, claims: pd.DataFrame, as_of: pd.Timestamp,
               classes=None) -> pd.DataFrame:
    """Trailing 12 month TCO, usage and value per app."""
    start = as_of - pd.DateOffset(months=12)
    used = t[(~t["excluded"]) & t["app"].notna() & (t["date"] > start) & (t["date"] <= as_of)]
    def dsum(df, col):  # exact Decimal sums per app
        return {a: sum((D(round(float(v), 2)) for v in g[col]), Decimal(0)) for a, g in df.groupby("app")}
    tco = dsum(used, "amount_usd")
    rec = dsum(used[used["type"] == "recurring"], "amount_usd")
    one = dsum(used[used["type"] == "one_time"], "amount_usd")
    c = eligible_claims(claims, apps["app"].astype(str).str.strip(), classes)
    cc = c[c["counted"]]
    econ = dsum(cc, "annual_amount")
    cash = dsum(cc[(cc["evidence_class"] == "verified") & cc["benefit_type"].isin(["cash_savings", "avoided_cost"])],
                "annual_amount")
    rows = []
    for _, a in apps.iterrows():
        name = a["app"]
        cost = tco.get(name, Decimal(0))
        e, k = econ.get(name, Decimal(0)), cash.get(name, Decimal(0))
        has_claims = name in econ
        r = roi(e, cost) if has_claims else Result(None, "No approved value claims yet; add evidence to measure ROI.")
        active = pd.to_numeric(a["active_users_30d"], errors="coerce")
        seats = pd.to_numeric(a["purchased_seats"], errors="coerce")
        seats = 0 if pd.isna(seats) else int(seats)
        if pd.isna(active):
            u = cpu = Result(None, "Active users not reported.")
        else:
            u = utilization(active, seats)
            cpu = cost_per_active_user(cost, active)
        nd = pd.to_numeric(a.get("notice_days", None), errors="coerce")
        rows.append({
            "app": name, "category": a["category"], "owner": a["owner"],
            "tco_12m": float(cost), "recurring": float(rec.get(name, 0)), "one_time": float(one.get(name, 0)),
            "economic_value": float(e), "cash_value": float(k),
            "net_value": float(e - cost), "roi": float(r.value) if r.ok else None, "roi_note": r.reason,
            "purchased": seats, "active": None if pd.isna(active) else int(active),
            "utilization": float(u.value) if u.ok else None,
            "cost_per_active": float(cpu.value) if cpu.ok else None,
            "renewal_date": pd.to_datetime(a["renewal_date"], errors="coerce"),
            "notice_days": 60 if pd.isna(nd) else int(nd),
            "claims": int((c["app"] == name).sum()), "has_value": bool(has_claims),
        })
    return pd.DataFrame(rows)


def portfolio_totals(roll: pd.DataFrame) -> dict:
    """ROI covers the apps that have evidence (eligible cost), so unmeasured apps do not drag it to look
    worse or better. Their cost is reported separately as unmeasured."""
    ev = roll[roll["has_value"] & (roll["tco_12m"] > 0)]
    orphan = roll[roll["has_value"] & (roll["tco_12m"] <= 0)]
    cost_all = D(round(float(roll["tco_12m"].sum()), 2))
    cost = D(round(float(ev["tco_12m"].sum()), 2))
    val, cash = D(ev["economic_value"].sum()), D(ev["cash_value"].sum())
    r = roi(val, cost) if len(ev) else Result(None, "No app has approved value evidence yet.")
    return {"cost_all": cost_all, "cost": cost, "unmeasured": cost_all - cost, "value": val, "net": val - cost,
            "roi": r, "cash": cash, "value_without_cost": D(orphan["economic_value"].sum()), "cash_roi": roi(cash, cost) if len(ev) else r}


# ---------- opportunities ----------

def opportunities(roll: pd.DataFrame, as_of: pd.Timestamp, util_floor: float = 80.0,
                  renewal_window_days: int = 120) -> pd.DataFrame:
    """Rule based savings ideas. Each has a range, confidence and the evidence behind it."""
    ops = []
    for _, r in roll.iterrows():
        seat_cost = r["recurring"] / r["purchased"] if r["purchased"] else 0
        # 1. unused licenses
        if pd.notna(r["utilization"]) and r["utilization"] < util_floor and r["purchased"] > 0:
            act = int(r["active"])
            target = int(round(act / (util_floor / 100))) if act else 0
            spare = max(0, int(r["purchased"]) - max(target, act))
            if spare > 0 and seat_cost > 0:
                v = spare * seat_cost
                ops.append(dict(app=r["app"], type="Reclaim unused licenses",
                                action=f"Cut {spare} of {r['purchased']} seats at renewal "
                                       f"(leaves room to reach {int(util_floor)}% use)",
                                low=0.6 * v, high=v, confidence="High",
                                evidence=f"{act} active of {r['purchased']} purchased "
                                         f"({r['utilization']:.0f}%), ${seat_cost:,.0f} per seat per year"))
        # 2. renewal coming up
        if pd.notna(r["renewal_date"]):
            days = (r["renewal_date"] - as_of).days
            notice = days - r["notice_days"]
            if 0 <= days <= renewal_window_days:
                ops.append(dict(app=r["app"], type="Renewal coming up",
                                action=(f"Renews in {days} days; notice deadline in {notice} days. " if notice >= 0 else
                                        f"Renews in {days} days; the {r['notice_days']} day notice deadline has passed. ")
                                       + "Negotiate with the usage data",
                                low=0.03 * r["recurring"], high=0.10 * r["recurring"],
                                confidence="Medium", evidence=f"${r['recurring']:,.0f} recurring spend; "
                                "3 to 10% is a planning range, not a quote"))
        # 3. not paying for itself
        if pd.notna(r["roi"]) and r["roi"] < 0 and r["tco_12m"] > 0:
            ops.append(dict(app=r["app"], type="Not paying for itself",
                            action="Review: retrain, downsize or retire",
                            low=0.0, high=-r["net_value"], confidence="Low",
                            evidence=f"Counted value ${r['economic_value']:,.0f} vs cost ${r['tco_12m']:,.0f}"))
    # 4. overlapping tools in the same category: keep the one more people use
    for cat, g in roll[roll["tco_12m"] > 0].groupby("category"):
        if len(g) > 1:
            g = g.sort_values(["active", "tco_12m"], ascending=False)
            keep, retire = g.iloc[0], g.iloc[1:]
            for _, small in retire.iterrows():
                if pd.notna(small["roi"]) and (pd.isna(keep["roi"]) or small["roi"] >= keep["roi"]):
                    continue  # it earns more per dollar than the tool we would keep
                # moving users needs seats on the tool we keep; pay for any beyond its spare seats
                spare = max(0, int(keep["purchased"]) - int(keep["active"])) if pd.notna(keep["active"]) else 0
                movers = int(small["active"]) if pd.notna(small["active"]) else 0
                extra = max(0, movers - spare)
                keep_seat = keep["recurring"] / keep["purchased"] if keep["purchased"] else 0
                net = small["recurring"] - extra * keep_seat
                if net <= 0:
                    continue
                ops.append(dict(app=small["app"], type="Overlapping tools",
                                action=f"{len(g)} {cat} tools. Move {_n(small['active'])} users from "
                                       f"{small['app']} to {keep['app']} ({_n(keep['active'])} active) and retire it",
                                low=0.5 * net, high=net, confidence="Medium",
                                evidence=f"{small['app']} costs ${small['recurring']:,.0f} a year; "
                                         + (f"{keep['app']} needs {extra} more seats (${extra * keep_seat:,.0f}). " if extra else
                                            f"{keep['app']} has {spare} spare seats. ")
                                         + "Check the teams do not use it for a different job; migration cost not included"))
    df = pd.DataFrame(ops, columns=["app", "type", "action", "low", "high", "confidence", "evidence"])
    if df.empty:
        return df.assign(mid=pd.Series(dtype=float), counts_in_total=pd.Series(dtype=bool))
    df["mid"] = (df["low"] + df["high"]) / 2
    rank = {"High": 0, "Medium": 1, "Low": 2}
    df = df.sort_values(["confidence", "mid"], key=lambda s: s.map(rank) if s.name == "confidence" else -s) \
        .reset_index(drop=True)
    # ideas on the same app overlap (you cannot cut seats on a tool you retire), so only the
    # largest idea per app counts toward the total
    df["counts_in_total"] = ~df.duplicated("app", keep=False) | (df["mid"] == df.groupby("app")["mid"].transform("max"))
    df.loc[df.duplicated(["app", "counts_in_total"]) & df["counts_in_total"], "counts_in_total"] = False
    return df


def _n(x) -> str:
    return "an unknown number of" if pd.isna(x) else f"{int(x)}"


def monthly_trend(t: pd.DataFrame, as_of=None) -> pd.DataFrame:
    """Matched spend by month, inside the same 12 month window as the headline cost."""
    used = t[~t["excluded"] & t["app"].notna()]
    if as_of is not None:
        used = used[(used["date"] > as_of - pd.DateOffset(months=12)) & (used["date"] <= as_of)]
    m = used.groupby(used["date"].dt.to_period("M"))["amount_usd"].sum().reset_index()
    m["month"] = m["date"].dt.to_timestamp()
    return m[["month", "amount_usd"]]
