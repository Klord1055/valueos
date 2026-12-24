# ValueOS evals

The question these answer: when a finance team uploads a messy spend export, does ValueOS still give the right number, and does it say plainly what it could not use?

Each case in `cases/` is four real shaped input files plus `expected.json`. The expected numbers were worked out by hand before the code ran, and the working sits in each file under `hand_calc`, so a reviewer can check the answer without trusting the code.

| Case | What it throws at the app |
|---|---|
| 01 clean baseline | Two apps, four clean lines, one value claim |
| 02 messy formats | `$1,200`, padded text, `SLACK TECHNOLOGIES LLC`, `March 15, 2026`, blank currency and department |
| 03 bad rows | Bad date, blank amount, unknown currency, unknown type, negative charge, duplicate, unmatched vendor, a line outside the 12 months |
| 04 refunds and FX | EUR and GBP lines, a refund typed positive, a credit typed negative, a padded currency code in the rate table |
| 05 vendor collision | Two apps from one vendor, a bare vendor charge, a near miss name, plus a manual mapping |
| 06 messy value claims | Overlapping, projected, pending, negative, unknown app, unreadable amount, unknown evidence class; then verified only |
| 07 injection | A script tag as an app name, an image tag in a claim source, spreadsheet formulas in vendor, owner and department |
| 08 schema errors | A missing column and a duplicated app |
| 09 empty file | Headers and no rows |
| 10 mixed dates | ISO, slash, padded and written out dates in one export |

## Run

```bash
python evals/run_evals.py            # score every case
python evals/run_evals.py --swap     # control: wrong answers must fail
python evals/run_evals.py --mutants  # control: planted bugs must be caught
python -m pytest -q                  # all of the above as hard gates, plus a 200,000 row file
```

## Controls, so a pass means something

- **Swapped answers:** every case is scored against the next case's expected file. All 10 must fail. A case that passes with someone else's answers checks nothing.
- **Planted bugs:** seven known mistakes are switched into the code one at a time (duplicates counted, refund sign kept, shared vendor given to one app, negative claims counted, ROI averaged instead of summed, strict date parsing, unescaped report). Each must make at least one case fail.
- **Repeat:** the suite runs twice and the result fingerprints must match.
- **Large file:** 200,000 spend lines must run end to end in under 30 seconds.

## Results, December 24, 2026

| Run | Result |
|---|---|
| Known-answer cases | 191 of 191 checks, 10 of 10 cases |
| Same cases on the code before this work | 144 of 191 checks, 6 of 10 cases |
| Swapped answers | 10 of 10 failed, as they must |
| Planted bugs | 7 of 7 caught |
| 200,000 row file | 2.9 s end to end (the matching step alone took 12.4 s before) |
| pytest | 55 passed |

What failed before and how it was fixed is in [FAILURE_LOG.md](FAILURE_LOG.md).
