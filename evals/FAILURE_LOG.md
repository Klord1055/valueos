# Failure log

Every failure the evals found, the evidence, and the fix. Nothing here is waived.

| # | Found by | What went wrong | Evidence before the fix | Fix | Now |
|---|---|---|---|---|---|
| F1 | 02, 10 | A date column with mixed formats, or one padded date, turned most lines into bad dates and dropped their spend | Case 02 total came out $100 instead of $1,450; 3 of 4 lines excluded | `parse_dates` reads ISO first, then each other line on its own, month first; a slash date that could mean two days gets an Ambiguous date issue | Pass |
| F2 | 05 | Two apps bought from one vendor: a bare vendor charge went silently to whichever app was listed last | $1,000 Microsoft charge booked to Microsoft 365 with no issue raised | Shared vendors map to Ambiguous vendor and show up in the data check; a manual mapping still wins | Pass |
| F3 | 06 | A negative value claim was counted and lowered value | A -$4,000 approved verified claim counted with no note | Negative claims are not counted and carry a note | Pass |
| F4 | 07 | App names and the workspace name went into the HTML report and two on-page cards without escaping | Report HTML built by string joins in `app.py`; `<script>` in an app name reached the file | Report built in `valueos/report.py` with every value escaped; on-page cards escape app names and actions | Pass |
| F5 | 07 | CSV export only neutralised formulas in text columns and missed tab and carriage return starts | `to_csv` checked `= + - @` on object columns only | `safe_csv` covers `= + - @`, tab and carriage return in every non numeric column and the headers | Pass |
| F6 | large file | Vendor matching ran once per line, sorting the vendor map each time | 200,000 lines: 12.4 s in matching alone | Match once per distinct vendor name | 2.9 s for the whole run |

## Open

| # | What | Why it is open |
|---|---|---|
| O1 | The Streamlit page itself was not started in this workspace | Streamlit is not installed here, and installing a project's listed packages waits on Klord's yes. The page now calls the same `run_workspace` the evals test |
