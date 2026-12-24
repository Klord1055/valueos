# ValueOS

A Python and Streamlit app that shows what every software investment is worth. Upload a spend file and an app list, or open the fictional sample company, and ValueOS shows:

- **The answer first:** the return on software that has evidence behind it, the savings you can act on, and which apps have no evidence yet.
- **Cost and value per app:** 12 month TCO (subscriptions, one time costs, refunds), license use, cost per active user, ROI, and every claim behind the value, including why a claim was or was not counted.
- **Savings ideas, ranked:** reclaim unused seats, renegotiate upcoming renewals, consolidate overlapping tools, and review apps that cost more than they return. Each idea comes with a range and a confidence level, and the total never double counts an app.
- **Data check:** unmatched vendors, duplicates, unknown currencies and blank departments, with a vendor mapping fix built into the page.
- **Business case:** NPV, IRR, payback, the break even adoption rate, and a sensitivity chart that shows which assumption matters most before you sign.
- **Report:** an executive summary plus HTML and CSV exports.

**Live demo:** https://klord-valueos.streamlit.app

## Why I built it

Companies pay for dozens of software tools but rarely know which ones pay off. I built ValueOS around the workflow a CFO cares about most: where the money goes, what it returns, and what to cut. The answer sits at the top for an executive, and every number traces back to its inputs for an analyst.

## How the numbers work

| Measure | Rule |
|---|---|
| Cost (TCO) | Spend lines matched to an app in the 12 months to the chosen date, net of refunds and credits, converted to USD |
| Value | Approved claims in the chosen evidence classes (verified, measured, estimated). Projections never count, and overlapping claims count once |
| ROI | (value − cost) / cost, computed from totals over the apps that have evidence. Missing evidence shows as n/a, never 0% |
| Cash ROI | Verified cash savings and avoided costs only. Saved time is economic value, not cash |
| Money | Python `Decimal`, rounded only for display |

Tests check the math against worked examples: a $72K cost with $198K of benefit gives a 175% ROI, and a portfolio costing $1.24M with $3.82M of value gives about 208.1%.

## Evals on messy files

Twelve hand-calculated cases in [`evals/`](evals/README.md) throw real export mess at the app: currency symbols, mixed date formats, duplicates, refunds typed with the wrong sign, two apps from one vendor, day first dates, hostile text. They pass 215 of 215 checks. Three controls keep the score honest: every answer nudged by 1% fails, every case fails when scored against another case's answers, and nine planted bugs are each caught. The same cases scored 157 of 215 on the code before the evals, and [the failure log](evals/FAILURE_LOG.md) lists what was fixed.

## Tech

Python, pandas, NumPy, Plotly, openpyxl, Streamlit, pytest. The logic lives in the `valueos` package as pure, tested functions, separate from the interface in `app.py`.

## Run it locally

```bash
pip install -r requirements.txt
streamlit run app.py
pip install -r requirements-dev.txt
python -m pytest -q
python evals/run_evals.py
```

## Cost

$0. The stack is open source (Streamlit, pandas, NumPy, Plotly, openpyxl), and the demo is hosted on Streamlit Community Cloud's free tier. There are no paid APIs, keys or AI services. All analysis is deterministic.

## Scope and limits

This version covers the core workflow: import, mapping, reconciliation, app profile, ROI evidence, opportunities, simulator and report. Uploaded files live only in the browser session; nothing is stored. Not built yet: accounts, multi tenant storage, live connectors (QuickBooks, HubSpot, Google Workspace), approvals workflow and generative AI. See `docs/DECISIONS.md`.

The sample company and every number in it are invented.

Built by Klord Fernandez Cayetano.
