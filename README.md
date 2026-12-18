# Demand Planning Copilot

[![CI](https://github.com/atharvasathaye/demand-planning-copilot/actions/workflows/ci.yml/badge.svg)](https://github.com/atharvasathaye/demand-planning-copilot/actions/workflows/ci.yml)

**Live demo:** https://demand-planning-copilot.streamlit.app · no login · synthetic data only

A replenishment-exception tool for a demand or supply planner. It answers one weekly question:

> **Which items need action before the next replenishment, why, and what changes when a supplier update arrives?**

The app forecasts demand per SKU, projects weekly stock against safety stock, and ranks the items that need an expedite, an order or a planner's review. A supplier's free-text message (for example *"PO-2011 for the patio storage box moves from week 2 to week 6"*) is turned by an LLM into a **proposed** change to one purchase-order line. Python validates every value against the PO records, the planner confirms, and the before/after impact is shown. All arithmetic is done in Python, and nothing is ever ordered or written back.

![Overview](docs/screenshots/01_overview.png)

> **Data disclosure:** every SKU, purchase order and number in this repository and the demo is synthetic and fictional, generated with a fixed seed. Nothing comes from a real company, customer or supplier, and none of the results describe real-world performance.

## What it shows

| Planner need | Where |
|---|---|
| What needs action this week, and how urgent it is | KPI strip and colour-coded exception table: EXPEDITE / ORDER / MANUAL REVIEW / MONITOR / OK |
| Why, in plain language | One-paragraph explanation per item, written from the computed result (no AI) |
| Projected stock vs safety stock, with incoming POs | Weekly balance chart. The week a new order would land is shaded |
| What a supplier message changes | Supplier-update panel: extract, validate, confirm, then a before/after table and an explanation |
| Supplier disruptions | Inbound watchlist: overdue, unconfirmed, canceled and changed PO lines |
| Whether the forecast can be trusted | Forecast-accuracy tab: held-out WAPE and bias per SKU against a naive baseline, including the SKUs where the method loses |
| An audit trail | Calculation trace (source rows and arithmetic), pipeline checks, input validation, and Excel report reconciliation |
| Something to hand on | Excel report with 7 sheets: summary, forecast, projected inventory, receipts, exceptions, assumptions, validation |

Guided demo buttons in the sidebar load sample situations: a supplier delay, a short shipment, a vague message, a prompt-injection attempt, and a promotion.

| Supplier delay confirmed: order 0 → 24 units | Prompt-injection attempt blocked before any model call |
|---|---|
| ![Delay impact](docs/screenshots/03_delay_impact.png) | ![Blocked](docs/screenshots/04_blocked.png) |

## How it works

```mermaid
flowchart LR
    subgraph Data["Synthetic CSVs (seed 42)"]
        A[sku / history / stock / inbound / promotions]
    end
    A --> V[ingest.py<br/>row-level validation<br/>no silent filling]
    V --> F[forecast.py + backtest.py<br/>MA4 / MA13 / seasonal naive<br/>per-SKU selection]
    F --> P[inventory.py<br/>weekly net balance<br/>order rule, expedite flag]
    P --> X[pipeline.py<br/>ranked exceptions + join checks]
    X --> UI[Streamlit UI]
    X --> XL[exports.py<br/>Excel report + reconciliation]

    N[Supplier message] --> S[ai.py screen<br/>injection / code / SQL / paths<br/>blocked before any model]
    S --> M{AI mode}
    M -->|Live| G[Gemini 3.1 Flash-Lite<br/>JSON schema, timeout, quotas]
    M -->|Recorded demo| R[recorded answers<br/>keyed by exact prompt]
    G --> Q[guard: strict schema +<br/>every field checked<br/>against PO records]
    R --> Q
    Q --> H[Planner confirms] --> SC[scenario.py<br/>applies to copies only] --> P
```

### Forecast
* **Target:** synthetic *unconstrained* demand (`demand_units`). Sales in stockout weeks are kept separately and never used as demand.
* **Methods:** 4-week mean, 13-week mean, and seasonal naive (same week last year). Historical promotion weeks are normalized by their known lift, and planned lifts are applied once. Forecasts are rounded once, half-up.
* **Selection:** per SKU, on rolling 8-week forecasts from origins 65–81 (weeks 65–88), by WAPE (MAE when actuals sum to zero), with ties going to the simplest method.
* **Held-out evaluation:** weeks 89–104 (origins 89–97), never used for selection, compared with a naive last-week forecast.
* SKUs with fewer than 4 valid weeks go to **manual review**, and no order is generated for them.

### Inventory policy
* Start = on hand − reserved. Each week: close = previous close + confirmed receipts − forecast. Backorders carry forward.
* An order placed now arrives at the start of week L+1. **Order = max(0, safety − close at L+1), rounded up to the case pack.**
* A stockout before week L+1 cannot be fixed by a regular order, so it is flagged **EXPEDITE**.
* Only *confirmed* PO lines due in weeks 1–8 count as supply. Overdue lines are flagged and not assumed to arrive.

### AI, with Python in control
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

See [docs/ai-usage.md](docs/ai-usage.md) for model choice, prompt history, evaluation results and how AI was used to build the project.

## Verified results (synthetic data)

| Check | Result |
|---|---|
| Automated tests (unit, integration, Streamlit AppTest, concurrency) | see [validation report](docs/validation-report.md) |
| Independent re-implementation (standard library only) vs exported Excel | 192/192 values match |
| Hand-check fixture | balances 50, 46, 6 → order 24. PO-104 moved to week 4: 50, 10, −30 → order 60 |
| Held-out forecast (792 pairs) | WAPE 13.8% vs 22.7% naive. Bias −7.4% (under-forecast). 2 of 11 SKUs lose to naive |
| Supplier-note extraction, **live Gemini run** (32 labelled notes, 28 API calls) | 12/12 clear notes exact, 15/15 invalid or malicious notes stopped, 0 unsafe proposals. The guard caught 4 wrong model proposals ([details](docs/ai-usage.md#evaluation)) |
| Windows 11 run (setup, tests, browser) | found 2 issues, both fixed ([validation report](docs/validation-report.md)) |

The numbers describe the synthetic generator, not real demand. [Limitations](docs/limitations.md) are listed openly.

## Run locally

Requires Python 3.12+ (numpy 2.5 does not support 3.11).

```bash
python -m venv .venv
# Windows: .venv\Scripts\activate    macOS/Linux: source .venv/bin/activate
pip install -r requirements-dev.txt
streamlit run app.py
python scripts/verify.py          # lint, data reproduction, tests, independent check, AI eval
```

Windows PowerShell shortcuts: `scripts\setup.ps1`, `scripts\demo.ps1`, `scripts\verify.ps1`.

**Live AI locally (optional, free):** create a key at [Google AI Studio](https://aistudio.google.com/apikey), copy `.streamlit/secrets.toml.example` to `.streamlit/secrets.toml`, and set `GEMINI_API_KEY`. The file is git-ignored. Free-tier prompts may be used by Google to improve its products, which is acceptable here only because all data is synthetic.

**Your own data:** choose *Upload my CSVs*. The headers must match `data/sample/`, documented in [docs/data-dictionary.md](docs/data-dictionary.md). Invalid files are rejected with file, row and column errors. Uploads stay in memory for your session only.

## Repository layout

```
app.py                    Streamlit entry point (thin)
src/dpc/                  generate · ingest · forecast · backtest · metrics · inventory · scenario
                          pipeline · ai · explain · narrative · exports · charts · ui
data/sample, data/fixture synthetic demo data and the hand-check fixture
ai/prompts, ai/replay     prompt templates and recorded model answers (keyed by prompt hash)
ai/eval                   labelled supplier notes and evaluation results
tests/                    pytest suite incl. Streamlit AppTest
scripts/                  verify, independent check, browser smoke test, recording helpers
docs/                     methodology, AI usage, validation report, limitations, maintenance
```

## Documentation
[Data dictionary](docs/data-dictionary.md) · [Decision log](docs/decision-log.md) · [AI usage](docs/ai-usage.md) · [Validation report](docs/validation-report.md) · [Limitations](docs/limitations.md) · [Maintenance](docs/maintenance.md)

## License
MIT. Built with Python, pandas, Streamlit, Plotly, Pydantic and openpyxl, with AI assistance as described in [docs/ai-usage.md](docs/ai-usage.md).
