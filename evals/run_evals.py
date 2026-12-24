"""ValueOS eval suite: hand-calculated known answers for messy spend files.

    python evals/run_evals.py            score every case, exit 1 if any check fails
    python evals/run_evals.py --swap     control: each case's inputs against the next case's answers must FAIL
    python evals/run_evals.py --mutants  control: each planted bug must be caught by at least one case
    python evals/run_evals.py --json     machine readable results

A case is a folder in evals/cases with the four input files and expected.json.
"""
from __future__ import annotations

import argparse
import contextlib
import hashlib
import io
import json
import math
import sys
from dataclasses import dataclass, field
from pathlib import Path

import pandas as pd

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from valueos import pipeline as PL
from valueos import portfolio as P
from valueos import report as R

CASES = ROOT / "evals" / "cases"
MONEY_TOL = 0.01
PCT_TOL = 1e-6
INPUT_FILES = ("transactions", "apps", "benefits", "fx")


@dataclass
class CaseResult:
    case: str
    checks: list[tuple[str, bool, str]] = field(default_factory=list)

    def add(self, name: str, ok: bool, detail: str = "") -> None:
        self.checks.append((name, bool(ok), detail))

    @property
    def passed(self) -> int:
        return sum(ok for _, ok, _ in self.checks)

    @property
    def ok(self) -> bool:
        return bool(self.checks) and all(ok for _, ok, _ in self.checks)


def load_inputs(case_dir: Path) -> dict[str, pd.DataFrame]:
    return {n: pd.read_csv(case_dir / f"{n}.csv", **PL.READ_CSV_KW) for n in INPUT_FILES}


def num(v):
    if v is None:
        return None
    if hasattr(v, "value"):  # engine Result
        v = v.value
    try:
        f = float(v)
    except (TypeError, ValueError):
        return None
    return None if math.isnan(f) else f


def same(expected, actual, tol=MONEY_TOL) -> bool:
    if expected is None:
        return num(actual) is None
    a = num(actual)
    return a is not None and abs(a - float(expected)) <= tol


def tol_for(key: str) -> float:
    return PCT_TOL if "roi" in key or key == "utilization" else MONEY_TOL


def check_numbers(res: CaseResult, label: str, expected: dict, actual: dict) -> None:
    for k, v in expected.items():
        present = isinstance(actual, dict) and k in actual
        got = actual.get(k) if present else None
        res.add(f"{label}.{k}", present and same(v, got, tol_for(k)),
                f"expected {v}, got {num(got) if present else 'no such field'}")


def score(exp: dict, inputs: dict, res: CaseResult, overrides=None, classes=None, prefix="") -> None:
    ws = PL.run_workspace(inputs["transactions"], inputs["apps"], inputs["benefits"], inputs["fx"],
                          exp.get("as_of", "2026-10-31"), classes or PL.DEFAULT_CLASSES, overrides=overrides)
    if "problems" in exp:
        res.add(prefix + "problems", ws.problems == exp["problems"], f"expected {exp['problems']}, got {ws.problems}")
    if not ws.ok:
        for section in ("reconciliation", "issues", "apps", "totals", "opportunities", "ledger", "security"):
            if section in exp:
                res.add(prefix + section, False, f"run stopped early: {ws.problems}")
        return
    if "reconciliation" in exp:
        check_numbers(res, prefix + "reconciliation", exp["reconciliation"], ws.reconciliation)
    if "issues" in exp:
        got = ws.issues["issue"].value_counts().to_dict()
        res.add(prefix + "issues", got == exp["issues"], f"expected {exp['issues']}, got {got}")
    if "ledger" in exp:
        led = ws.ledger.set_index(ws.ledger["txn_id"].astype(str))
        for tid, fields in exp["ledger"].items():
            for k, v in fields.items():
                got = led.loc[tid, k] if tid in led.index else None
                if k == "date":
                    got = None if got is None or pd.isna(got) else f"{got:%Y-%m-%d}"
                    ok = got == v
                elif k == "amount_usd":
                    ok = same(v, got)
                else:
                    ok = got == v
                res.add(f"{prefix}ledger.{tid}.{k}", ok, f"expected {v}, got {got}")
    if "apps" in exp:
        roll = ws.rollup.set_index("app")
        for app, fields in exp["apps"].items():
            if app not in roll.index:
                res.add(f"{prefix}apps.{app}", False, "app missing from rollup")
                continue
            check_numbers(res, f"{prefix}apps.{app}", fields, roll.loc[app].to_dict())
    if "totals" in exp:
        check_numbers(res, prefix + "totals", exp["totals"], ws.totals)
    if "opportunities" in exp:
        ops = ws.opportunities
        got = sorted((r["app"], r["type"], round(r["low"], 2), round(r["high"], 2)) for _, r in ops.iterrows())
        want = sorted((o["app"], o["type"], round(o["low"], 2), round(o["high"], 2)) for o in exp["opportunities"])
        res.add(prefix + "opportunities", got == want, f"expected {want}, got {got}")
    if "ops_total" in exp:
        tot = float(ws.opportunities.loc[ws.opportunities["counts_in_total"], "mid"].sum()) \
            if not ws.opportunities.empty else 0.0
        res.add(prefix + "ops_total", same(exp["ops_total"], tot), f"expected {exp['ops_total']}, got {tot}")
    if "claims_counted" in exp:
        c = ws.claims_checked
        got = sorted(c.loc[c["counted"], "claim_id"].astype(str)) if c is not None else []
        res.add(prefix + "claims_counted", got == sorted(exp["claims_counted"]),
                f"expected {sorted(exp['claims_counted'])}, got {got}")
    if "claim_notes" in exp:
        notes = ws.claims_checked.set_index(ws.claims_checked["claim_id"].astype(str))["note"]
        for cid, text in exp["claim_notes"].items():
            got = str(notes.get(cid, ""))
            res.add(f"{prefix}claim_notes.{cid}", text.lower() in got.lower(), f"expected '{text}' in '{got}'")
    if "security" in exp:
        check_security(res, prefix, exp["security"], ws, inputs)


def check_security(res: CaseResult, prefix: str, sec: dict, ws, inputs) -> None:
    roll = ws.rollup
    lines = [f"Best app: {a}" for a in roll["app"]] + [f"Source: {s}" for s in inputs["benefits"]["source"]]
    report = R.build_report_html("Sample <b>co</b>", "October 31, 2026", ["verified"], lines,
                                 roll[["app", "owner", "tco_12m"]], ws.opportunities)
    for bad in sec.get("report_must_not_contain", []):
        res.add(f"{prefix}security.report_has_no:{bad}", bad not in report, "raw text reached the HTML report")
    for good in sec.get("report_must_contain", []):
        res.add(f"{prefix}security.report_has:{good}", good in report, "escaped text not found")
    cells = []
    for df in (ws.ledger, ws.apps, roll):
        back = pd.read_csv(io.BytesIO(R.safe_csv(df)), dtype=str, keep_default_na=False)
        cells += list(back.columns) + [c for col in back.columns for c in back[col]]
    for start in sec.get("csv_cells_neutralised", []):
        hits = [c for c in cells if start in c]
        ok = bool(hits) and all(c.startswith("'") for c in hits)
        res.add(f"{prefix}security.csv_neutralised:{start}", ok, f"cells: {hits}")


def run_case(case_dir: Path, expected_from: Path | None = None) -> CaseResult:
    exp = json.loads(((expected_from or case_dir) / "expected.json").read_text())
    inputs = load_inputs(case_dir)
    res = CaseResult(case_dir.name if expected_from is None else f"{case_dir.name} vs {expected_from.name}")
    try:
        score(exp, inputs, res)
        for v in exp.get("variants", []):
            score({**{k: x for k, x in v.items() if k not in ("name", "overrides", "classes")}, "as_of": exp.get("as_of")},
                  inputs, res, v.get("overrides"), v.get("classes"), prefix=f"[{v['name']}] ")
    except Exception as exc:
        res.add("no_crash", False, f"{type(exc).__name__}: {exc}")
    return res


def case_dirs() -> list[Path]:
    return sorted(p for p in CASES.iterdir() if (p / "expected.json").exists())


def run_suite() -> list[CaseResult]:
    return [run_case(d) for d in case_dirs()]


def run_swaps() -> list[CaseResult]:
    dirs = case_dirs()
    return [run_case(d, dirs[(i + 1) % len(dirs)]) for i, d in enumerate(dirs)]


def fingerprint(results: list[CaseResult]) -> str:
    blob = json.dumps([(r.case, r.checks) for r in results], default=str)
    return hashlib.sha256(blob.encode()).hexdigest()


# ---------- mutants: planted bugs the suite must catch ----------

def _ignore_duplicates(orig):
    def f(*a, **k):
        t, issues = orig(*a, **k)
        t["excluded"] = t["amount_usd"].isna() | t["date"].isna()
        return t, issues
    return f


def _keep_refund_sign(orig):
    def f(*a, **k):
        t, issues = orig(*a, **k)
        t["amount_usd"] = t["amount"] * t["fx_rate"]
        return t, issues
    return f


def _last_vendor_wins(apps, overrides=None):
    m = {}
    for _, r in apps.iterrows():
        m[P.normalize_name(r["vendor"])] = r["app"]
        m[P.normalize_name(r["app"])] = r["app"]
    for k, v in (overrides or {}).items():
        m[P.normalize_name(k)] = v
    return m


def _count_negative_claims(orig):
    def f(*a, **k):
        c = orig(*a, **k)
        neg = c["note"].str.startswith("Negative")
        c.loc[neg, "counted"] = True
        return c
    return f


def _average_roi(orig):
    def f(roll):
        out = orig(roll)
        ev = roll[roll["has_value"] & (roll["tco_12m"] > 0)]
        if len(ev):
            from valueos.engine import D, Result
            out["roi"] = Result(D(ev["roi"].mean()))
        return out
    return f


def _first_prefix_wins(raw, vmap):
    n = P.normalize_name(raw)
    if n in vmap:
        return vmap[n]
    for key, app in sorted(vmap.items(), key=lambda kv: -len(kv[0])):
        if key and (key in n.split() or n.startswith(key + " ") or key.startswith(n + " ")):
            return app
    return None


class _NoEscape:
    @staticmethod
    def escape(s, quote=True):
        return s


MUTANTS = {
    "duplicates counted twice": lambda: (P, "prepare_transactions", _ignore_duplicates(P.prepare_transactions)),
    "refund typed positive raises cost": lambda: (P, "prepare_transactions", _keep_refund_sign(P.prepare_transactions)),
    "shared vendor silently given to last app": lambda: (P, "build_vendor_map", _last_vendor_wins),
    "negative value claims counted": lambda: (P, "eligible_claims", _count_negative_claims(P.eligible_claims)),
    "portfolio ROI as average of app ROIs": lambda: (P, "portfolio_totals", _average_roi(P.portfolio_totals)),
    "strict date parsing": lambda: (P, "parse_dates", lambda s: pd.to_datetime(s, errors="coerce")),
    "report text not escaped": lambda: (R, "html", _NoEscape),
    "slash dates always month first": lambda: (P, "slash_order", lambda s: None),
    "vendor name prefix given to the first app": lambda: (P, "match_vendor", _first_prefix_wins),
}


NUMERIC_SECTIONS = ("reconciliation", "totals")


def perturbations(exp: dict):
    """Every numeric answer in a case, nudged by 1% (or by 1 when it is zero), one at a time."""
    def nudge(v):
        return v + (abs(v) * 0.01 if v else 1)
    for section in NUMERIC_SECTIONS:
        for k, v in exp.get(section, {}).items():
            if isinstance(v, (int, float)) and not isinstance(v, bool):
                yield f"{section}.{k}", {**exp, section: {**exp[section], k: nudge(v)}}
    for app, fields in exp.get("apps", {}).items():
        for k, v in fields.items():
            if isinstance(v, (int, float)) and not isinstance(v, bool):
                yield f"apps.{app}.{k}", {**exp, "apps": {**exp["apps"], app: {**fields, k: nudge(v)}}}
    if exp.get("opportunities"):
        o = exp["opportunities"]
        yield "opportunities.high", {**exp, "opportunities": [{**o[0], "high": nudge(o[0]["high"])}] + o[1:]}


def run_perturbations() -> list[tuple[str, str]]:
    """Each nudged answer must fail. A nudge that still passes means that check cannot tell right from wrong."""
    blind = []
    for d in case_dirs():
        exp = json.loads((d / "expected.json").read_text())
        inputs = load_inputs(d)
        for name, wrong in perturbations(exp):
            res = CaseResult(d.name)
            score({k: v for k, v in wrong.items() if k != "variants"}, inputs, res)
            if res.ok:
                blind.append((d.name, name))
    return blind


@contextlib.contextmanager
def planted(name: str):
    module, attr, fake = MUTANTS[name]()
    real = getattr(module, attr)
    setattr(module, attr, fake)
    try:
        yield
    finally:
        setattr(module, attr, real)


def run_mutants() -> dict[str, list[str]]:
    caught = {}
    for name in MUTANTS:
        with planted(name):
            caught[name] = [r.case for r in run_suite() if not r.ok]
    return caught


def main(argv=None) -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--swap", action="store_true")
    ap.add_argument("--mutants", action="store_true")
    ap.add_argument("--perturb", action="store_true")
    ap.add_argument("--json", action="store_true")
    args = ap.parse_args(argv)

    if args.perturb:
        total = sum(len(list(perturbations(json.loads((d / "expected.json").read_text())))) for d in case_dirs())
        blind = run_perturbations()
        for case, name in blind:
            print(f"BLIND  {case}: {name} still passes when its answer is 1% off")
        print(f"Perturbed answers: {total - len(blind)}/{total} rejected")
        return 1 if blind else 0

    if args.mutants:
        caught = run_mutants()
        missed = [m for m, cases in caught.items() if not cases]
        for m, cases in caught.items():
            print(f"{'CAUGHT' if cases else 'MISSED'}  {m}: {', '.join(cases) or 'no case failed'}")
        print(f"\nMutation score: {len(caught) - len(missed)}/{len(caught)} planted bugs caught")
        return 1 if missed else 0

    results = run_swaps() if args.swap else run_suite()
    if args.json:
        print(json.dumps([{"case": r.case, "passed": r.passed, "total": len(r.checks), "ok": r.ok,
                           "failures": [(n, d) for n, ok, d in r.checks if not ok]} for r in results], indent=2))
    else:
        for r in results:
            status = "PASS" if r.ok else "FAIL"
            print(f"{status}  {r.case}: {r.passed}/{len(r.checks)} checks")
            if not args.swap:
                for n, ok, d in r.checks:
                    if not ok:
                        print(f"      x {n}: {d}")
    if args.swap:
        vacuous = [r.case for r in results if r.ok]
        print(f"\nSwap control: {len(results) - len(vacuous)}/{len(results)} swapped pairs failed as they must")
        return 1 if vacuous else 0
    total = sum(len(r.checks) for r in results)
    passed = sum(r.passed for r in results)
    print(f"\nScore: {passed}/{total} checks, {sum(r.ok for r in results)}/{len(results)} cases. "
          f"Fingerprint {fingerprint(results)[:12]}")
    return 0 if all(r.ok for r in results) else 1


if __name__ == "__main__":
    sys.exit(main())
