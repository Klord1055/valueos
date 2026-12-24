# Failure log

Every failure the evals or the independent review found, the evidence, and the fix. Nothing here is waived.

| # | Found by | What went wrong | Evidence before the fix | Fix | Now |
|---|---|---|---|---|---|
| F1 | 02, 10 | A date column with mixed formats, or one padded date, turned most lines into bad dates and dropped their spend | Case 02 total came out $100 instead of $1,450; 3 of 4 lines excluded | `parse_dates` reads ISO first, then each other line on its own, month first; a slash date that could mean two days gets an Ambiguous date issue | Pass |
| F2 | 05 | Two apps bought from one vendor: a bare vendor charge went silently to whichever app was listed last | $1,000 Microsoft charge booked to Microsoft 365 with no issue raised | Shared vendors map to Ambiguous vendor and show up in the data check; a manual mapping still wins | Pass |
| F3 | 06 | A negative value claim was counted and lowered value | A -$4,000 approved verified claim counted with no note | Negative claims are not counted and carry a note | Pass |
| F4 | 07 | App names and the workspace name went into the HTML report and two on-page cards without escaping | Report HTML built by string joins in `app.py`; `<script>` in an app name reached the file | Report built in `valueos/report.py` with every value escaped; on-page cards escape app names and actions | Pass |
| F5 | 07 | CSV export only neutralised formulas in text columns and missed tab and carriage return starts | `to_csv` checked `= + - @` on object columns only | `safe_csv` covers `= + - @`, tab and carriage return in every non numeric column and the headers | Pass |
| F7 | review, 12 | A vendor string that was only the start of two app names, such as Microsoft for Microsoft Teams and Microsoft 365, went to the first app | `match_vendor('Microsoft')` returned Microsoft Teams with no issue | A string that could extend to more than one app is Ambiguous vendor | Pass |
| F8 | review, 12 | A manual mapping for a bare vendor also captured longer names, so Microsoft Azure followed a mapping meant for Microsoft | Azure charges went to the mapped app | Manual mappings match the exact name only | Pass |
| F9 | review, 11 | Day first files were read inconsistently: 13/02 as day first but 03/02 as month first, which can move a line in or out of the 12 months | 03/02/2026 read as March 2 in a day first file | The file's own dates decide the order; a date is flagged only when the file does not settle it | Pass |
| F6 | large file | Vendor matching ran once per line, sorting the vendor map each time | 200,000 lines: 12.4 s in matching alone | Match once per distinct vendor name | 2.9 s for the whole run |

## Stress test, December 24, 2026

| # | Input | Before | Fix | Now |
|---|---|---|---|---|
| S1 | An amount of `inf` | Crash (Decimal error) | Infinite amounts are Bad amount | Pass |
| S2 | Dates with times and a time zone (`2026-01-16T08:00:00Z`) in one column | Crash | Time zone stamps become plain dates and times | Pass |
| S3 | Accounting negatives `(1,200.00)` | Bad amount, line dropped | Read as -1,200 | Pass |
| S4 | Headers like ` TXN_ID ` or `Date` | Stopped: missing columns | Headers are trimmed and lowercased | Pass |
| S5 | CSV saved by Excel on Windows (cp1252) or as UTF-16 | Could not read the file | Upload reader tries UTF-8, UTF-16 and cp1252 | Pass |
| S6 | The same app twice in different case, or an app with no name | Silently merged or kept as `nan` | Stopped with a plain error | Pass |

18 stress tests hold these, plus huge amounts, 50,000 character names, hostile text, repeated runs and 1,000,000 messy rows (about 15 s). 9 of the 18 fail on the code before this round.

## Open

| # | What | Why it is open |
|---|---|---|
| O1 | The Streamlit page itself was not started in this workspace | Streamlit is not installed here, and installing a project's listed packages waits on Klord's yes. The page now calls the same `run_workspace` the evals test |
