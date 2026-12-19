# Methodology

How the plan, the forecasts and the supplier-update workflow are calculated. All data is synthetic.

## Forecast
* **Target:** synthetic *unconstrained* demand (`demand_units`). Sales in stockout weeks are kept separately and never used as demand.
* **Methods:** 4-week mean, 13-week mean, and seasonal naive (same week last year). Historical promotion weeks are normalized by their known lift, and planned lifts are applied once. Forecasts are rounded once, half-up.
* **Selection:** per SKU, on rolling 8-week forecasts from origins 65–81 (weeks 65–88), by WAPE (MAE when actuals sum to zero), with ties going to the simplest method.
* **Held-out evaluation:** weeks 89–104 (origins 89–97), never used for selection, compared with a naive last-week forecast.
* SKUs with fewer than 4 valid weeks go to **manual review**, and no order is generated for them.

## Inventory policy
* Start = on hand − reserved. Each week: close = previous close + confirmed receipts − forecast. Backorders carry forward.
* An order placed now arrives at the start of week L+1. **Order = max(0, safety − close at L+1), rounded up to the case pack.**
* A stockout before week L+1 cannot be fixed by a regular order, so it is flagged **EXPEDITE**.
* Only *confirmed* PO lines due in weeks 1–8 count as supply. Overdue lines are flagged and not assumed to arrive.

## AI, with Python in control
1. **Screen first.** Messages containing instructions to the model, code, SQL, file paths, links or bulk/unsupported actions are blocked and never sent to a model.
2. **Constrained output.** The model returns one JSON object (PO line, item, ETA week or date, quantity, verbatim evidence) under a strict schema.
3. **Guard.** Python checks that the PO exists, is confirmed and is within the horizon. It also checks that the evidence is a verbatim quote, the item matches the PO, stated old values match the records, dates map to the right planning week and appear in the text, quantities are plausible, and that every week number, quantity and PO ID mentioned in the note is accounted for. Ambiguous notes require an explicit planner selection.
4. **Human confirmation.** Only then is the change applied, to copies of the data, with undo and reset.
5. **Explanations without numbers.** The explanation model sees only fact *descriptions*. It writes `{F_ORDER_SCEN}`-style placeholders that Python fills in. Any bare digit, unknown placeholder, direction error or savings claim swaps in standard text.

| AI mode | What happens | Label in the UI |
|---|---|---|
| **Recorded demo** (default) | Replays model answers recorded for the built-in notes. No network | `RECORDED · <model> · <date> · not live` |
| **Live AI** | Calls Google Gemini (`gemini-3.1-flash-lite`, free tier) for any message, with a 20 s timeout, bounded retries, a shared daily cap, per-session and spacing limits, and a circuit breaker. Falls back to recorded answers or the file workflow | `LIVE · <model> · <ms>` |
| File workflow | Download the sanitized prompt, run it in any assistant, and paste the JSON back. It is validated the same way | `IMPORTED` |

## Action statuses

| Status | Definition |
|---|---|
| EXPEDITE | Projected to run out before an order placed today can arrive (lead time + 1-week review). A regular order cannot prevent the gap: expedite or transfer stock. The order needed for later weeks is also shown. |
| ORDER | Projected stock in the arrival week of an order placed today is below safety stock. Order now; the quantity restores safety stock and is rounded up to the case pack. |
| MANUAL REVIEW | No automatic recommendation: the item has no stock snapshot for the planning date or no usable demand history. |
| MONITOR | No order is needed this week, but stock falls below safety stock later in the 8-week horizon. Next week's review handles it. |
| HEALTHY | Stays at or above safety stock for all 8 weeks with confirmed supply. No action. (Shown as `OK` in the engine's internal tables.) |

The definitions are kept in one place in code (`src/dpc/theme.py`) and shown in the app, this document and the Excel assumptions sheet.

## KPIs

| KPI | Calculation |
|---|---|
| Items requiring action | count of EXPEDITE + ORDER items |
| Projected stockouts | count of EXPEDITE items |
| Recommended order value | Σ order units × unit cost over all items (purchasing that would be committed, not a saving) |
| Manual review | count of MANUAL REVIEW items |
| Forecast error (WAPE) | Σ|forecast − actual| / Σ actual over held-out weeks, selected methods; compared with a naive last-week forecast |
| Relative error reduction | 1 − WAPE(selected) / WAPE(naive), from unrounded values (38.9% on the demo data; the percentage-point gap is 8.8) |

After a confirmed change, each KPI shows the difference from the baseline plan in a neutral colour: more purchasing can be the right answer when it prevents a stockout.
