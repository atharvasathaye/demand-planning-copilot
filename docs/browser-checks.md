# Published app check

URL: https://demand-planning-copilot.streamlit.app/ · mode: hosted (iframe) · 2026-12-19 13:21

**16/16 checks passed**

| # | Check | Result | Detail |
|---|---|---|---|
| 1 | Loads without login; synthetic-data notice visible | PASS | hosted (iframe) |
| 2 | Baseline KPIs: 4 items requiring action, $4,845 | PASS | 4 / $4,845 |
| 3 | Desktop: no page-wide horizontal scroll | PASS | scrollWidth 1440 vs viewport 1440 |
| 4 | Guided example: supplier delay extracted and validated | PASS | message loaded, proposal validated |
| 5 | Confirm: impact panel shows +$1,488 and HG-001 MONITOR → ORDER | PASS | impact panel shown |
| 6 | Overview after confirmation: 5 items, $6,333 | PASS | 5 / $6,333 |
| 7 | Excel download (from inside the app frame) reopens and reconciles | PASS | summary (6333, 4845, 1488); action queue total 6,333.00 |
| 8 | Purchasing brief matches the workbook | PASS | baseline, total, delta, SKU |
| 9 | Reset returns to the baseline | PASS | $4,845 |
| 10 | Suspicious message blocked before the model; no confirm button | PASS |  |
| 11 | Ambiguous message asks the planner to choose | PASS |  |
| 12 | Forecast page: 38.9% relative reduction, weak items disclosed | PASS | 38.9% |
| 13 | Audit page renders trail, data health and reconciliation | PASS |  |
| 14 | Hand-check: FX-01 order 24 → 60 after PO-104 delay | PASS | FX-01 order 24 -> 60 |
| 15 | Phone (390x844): renders, primary action visible, no page-wide horizontal scroll | PASS | scrollWidth 390 vs viewport 390 |
| 16 | Phone: proposal below the message, confirmation works, revised order visible | PASS | stacked=True, controls fit=True |

The first hosted run read the previous screen during three Streamlit reruns. The runner now waits for the cloud rerun to finish and for the expected confirmation and reset states. The same assertions passed on the repeat run.

# Local app check

URL: Local Streamlit · mode: local (no iframe) · 2026-12-19 13:18

**16/16 checks passed**

| # | Check | Result | Detail |
|---|---|---|---|
| 1 | Loads without login; synthetic-data notice visible | PASS | local (no iframe) |
| 2 | Baseline KPIs: 4 items requiring action, $4,845 | PASS | 4 / $4,845 |
| 3 | Desktop: no page-wide horizontal scroll | PASS | scrollWidth 1440 vs viewport 1440 |
| 4 | Guided example: supplier delay extracted and validated | PASS | message loaded, proposal validated |
| 5 | Confirm: impact panel shows +$1,488 and HG-001 MONITOR → ORDER | PASS | impact panel shown |
| 6 | Overview after confirmation: 5 items, $6,333 | PASS | 5 / $6,333 |
| 7 | Excel download (from inside the app frame) reopens and reconciles | PASS | summary (6333, 4845, 1488); action queue total 6,333.00 |
| 8 | Purchasing brief matches the workbook | PASS | baseline, total, delta, SKU |
| 9 | Reset returns to the baseline | PASS | $4,845 |
| 10 | Suspicious message blocked before the model; no confirm button | PASS |  |
| 11 | Ambiguous message asks the planner to choose | PASS |  |
| 12 | Forecast page: 38.9% relative reduction, weak items disclosed | PASS | 38.9% |
| 13 | Audit page renders trail, data health and reconciliation | PASS |  |
| 14 | Hand-check: FX-01 order 24 → 60 after PO-104 delay | PASS | FX-01 order 24 -> 60 |
| 15 | Phone (390x844): renders, primary action visible, no page-wide horizontal scroll | PASS | scrollWidth 390 vs viewport 390 |
| 16 | Phone: proposal below the message, confirmation works, revised order visible | PASS | stacked=True, controls fit=True |
