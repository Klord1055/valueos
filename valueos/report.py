"""Exports a user can download: CSV with spreadsheet formulas neutralised, and an HTML report
where every value from an uploaded file is escaped."""
from __future__ import annotations

import html

import unicodedata

import pandas as pd

FORMULA_STARTS = ("=", "+", "-", "@", "\t", "\r", "\n")
REPORT_CSS = ("body{font-family:Arial;max-width:900px;margin:30px auto;color:#111}"
              "table{border-collapse:collapse;width:100%}td,th{border:1px solid #ccc;padding:6px;font-size:13px}"
              "th{background:#EEF2FB}")
METHOD = ("ROI = (value - cost) / cost from portfolio totals. Value counts approved, non projected claims; "
          "overlapping claims once. Missing evidence is shown as n/a, never 0%.")


def neutralise_formula(v):
    """Inspect display prefixes without changing ordinary text or numeric cells."""
    if not isinstance(v, str):
        return v
    for char in v:
        if unicodedata.normalize("NFKC", char).startswith(FORMULA_STARTS):
            return "'" + v
        if not char.isspace() and unicodedata.category(char) not in ("Cc", "Cf"):
            break
    return v


def safe_csv(df: pd.DataFrame) -> bytes:
    out = df.copy()
    for pos, (_, column) in enumerate(out.items()):
        if not pd.api.types.is_numeric_dtype(column) and not pd.api.types.is_datetime64_any_dtype(column):
            out.isetitem(pos, column.map(neutralise_formula))
    out.columns = [neutralise_formula(str(c)) for c in out.columns]
    return out.to_csv(index=False, lineterminator="\r\n").encode()


def build_report_html(workspace: str, period_label: str, classes, lines: list[str],
                      apps_view: pd.DataFrame, ideas: pd.DataFrame) -> str:
    def fmt(v):
        return f"{v:,.0f}"
    e = html.escape
    ideas_html = "" if ideas.empty else ideas.to_html(index=False, float_format=fmt, escape=True)
    return ("<html><head><meta charset='utf-8'><title>ValueOS report</title>"
            f"<style>{REPORT_CSS}</style></head><body>"
            f"<h1>ValueOS report: {e(workspace)}</h1><p>12 months ending {e(period_label)}. Evidence counted: "
            f"{e(', '.join(classes))}. Amounts in USD.</p><ul>"
            + "".join(f"<li>{e(ln)}</li>" for ln in lines) + "</ul>"
            "<h2>Apps</h2>" + apps_view.to_html(index=False, float_format=fmt, na_rep="n/a", escape=True)
            + "<h2>Savings ideas</h2>" + ideas_html
            + f"<h2>Method</h2><p>{e(METHOD)}</p></body></html>")
