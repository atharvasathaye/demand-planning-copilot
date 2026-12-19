# Demand Planning Copilot

[![CI](https://github.com/atharvasathaye/demand-planning-copilot/actions/workflows/ci.yml/badge.svg)](https://github.com/atharvasathaye/demand-planning-copilot/actions/workflows/ci.yml)

**A supplier delays 40 storage boxes by four weeks. What should the planner order today?**

[**Open the live app**](https://demand-planning-copilot.streamlit.app/) · [**View the walkthrough**](https://atharvasathaye.github.io/demand-planning-copilot/) · [Validation report](docs/validation-report.md)

Select **Try a supplier delay → Extract proposal → Confirm change to PO-2011**. The recommendation changes from zero to **24 units**. That adds **$1,488** to planned purchases and brings week 4 closing inventory back to its 40-unit safety target. If no further orders are placed, the projection turns negative in week 7.

The walkthrough opens independently of Streamlit. All figures are synthetic. The default demo replays recorded model responses. Python validates the proposal, and only a planner can approve it. No orders are placed.

![Planning overview: KPIs, guided example and action queue](docs/screenshots/01_overview.png)

**Try two more decisions**

- In Supplier updates, choose **Ambiguous PO** and extract the proposal. The planner must resolve the missing information.
- Expand **Inbound purchase orders and other planning scenarios** and change the promotion lift. Applying it starts a fresh comparison with the baseline. Download the purchasing brief for a printable summary or **Export** for the reconciled Excel workbook.

![Demo: supplier delay from message to revised order, about 19 seconds](docs/screenshots/demo.gif)

> **Synthetic data.** Every SKU, purchase order and figure is fictional, generated with a fixed seed. Nothing comes from a real company, customer or supplier, and the results describe the generator, not real-world performance.

## Business scenario

A fictional distribution center with 12 home-and-garden SKUs, 104 weeks of demand history, inbound purchase orders and planned promotions. The planning week starts Monday, Dec 14, 2026, and the horizon is 8 weeks.

**Example disruption.** The supplier writes: *"Move PO-2011 for the patio storage box from week 2 to week 6. Quantity unchanged."* The 40 units the plan counted on in week 2 now arrive in week 6.

| | Before | After the confirmed delay | Change |
|---|---|---|---|
| Items requiring action | 4 | 5 | +1 |
| Recommended order value | $4,845 | $6,333 | +$1,488 additional purchasing |
| HG-001 patio storage box | MONITOR, order 0 | ORDER, 24 units (6 cases of 4) | stock would close week 4 at 16 units vs a safety stock of 40 |

The extra purchasing is not a saving: it is the order needed to keep HG-001 at safety stock once the delayed receipt is removed from weeks 2–5.

| AI proposal, validated in Python, waiting for approval | Impact after confirmation |
|---|---|
| ![Proposal with fields marked as AI-extracted, from PO records, or needing approval](docs/screenshots/03_proposal.png) | ![Impact panel: 4 → 5 items, $4,845 → $6,333, HG-001 0 → 24 units](docs/screenshots/04_impact.png) |

## Features

- **Planning overview:** five KPIs with definitions, a guided example, a filterable action queue (status, search, category) with click-to-select rows, and a projection chart per item that shows safety stock, backorders, incoming POs and the recommended order.
- **Supplier updates:** sample messages (delay, short shipment, ambiguous PO, prompt-injection attempt, new message), a five-step workflow indicator, a proposal table that separates AI-extracted values from PO records, and confirm / edit / discard. Nothing is applied without confirmation.
- **Forecast performance:** held-out WAPE against a naive baseline (38.9% lower error), bias by SKU, and the two SKUs where the method loses, with guidance on how to handle them.
- **Data quality & audit:** a decision trail from source data to final recommendation, 11 data-health checks, a per-SKU calculation trace, pipeline checks, and Excel reconciliation.
- **Excel export:** an Executive Summary (scenario, exceptions, purchasing vs baseline, priority actions, limitations) plus filterable sheets with business column names, all reconciled after reopening.
- **AI modes:** *Recorded demo* (default, no API call) and *Live AI* (Google Gemini, free tier, rate-limited), with a file workflow for any other assistant.

## Architecture

```mermaid
flowchart LR
    A[Synthetic CSVs<br/>sku · history · stock · inbound · promotions] --> V[ingest.py<br/>row-level validation]
    V --> F[forecast.py + backtest.py<br/>per-SKU method selection]
    F --> P[inventory.py<br/>weekly balance · order rule · expedite flag]
    P --> X[pipeline.py<br/>ranked exceptions + checks]
    X --> UI[Streamlit UI<br/>ui.py · charts.py · theme.py]
    X --> XL[exports.py<br/>Excel + reconciliation]
    N[Supplier message] --> S[Python screen<br/>injection · code · SQL · links]
    S --> M{AI mode}
    M -->|Live| G[Gemini 3.1 Flash-Lite<br/>JSON schema · limits]
    M -->|Recorded| R[recorded answers]
    G --> Q[Python guard<br/>every field vs PO records]
    R --> Q
    Q --> H[Planner confirms] --> SC[scenario.py<br/>changes copies only] --> P
```

## Method in brief

- **Forecast:** 4-week mean, 13-week mean or same-week-last-year, chosen per SKU on earlier weeks by WAPE and reported on weeks never used for selection. Target is unconstrained demand; promotion weeks are normalized.
- **Inventory:** close = previous close + confirmed receipts − forecast. An order placed now lands in week L+1; order = safety stock − projected close that week, rounded up to the case pack. A stockout before L+1 is flagged EXPEDITE.
- **AI, with Python in control:** the model only proposes a change to one PO line. Python screens the message, parses the answer strictly, checks every value against the records and the message text, and requires planner confirmation. Explanations use placeholders that Python fills, so the model never writes a number. All arithmetic is Python.

Details: [methodology](docs/methodology.md) · [AI usage and evaluation](docs/ai-usage.md) · [data dictionary](docs/data-dictionary.md).

## Testing evidence

| Check | Result |
|---|---|
| Automated tests (unit, integration, Streamlit AppTest for every page, concurrency, design-token contrast) | all pass in CI on Python 3.12 and 3.13 ([validation report](docs/validation-report.md)) |
| Independent re-implementation (standard library only) vs exported Excel | 192/192 values match |
| Browser test (Playwright, desktop and phone, local and public Streamlit) | [16/16 checks](docs/browser-checks.md) |
| Hand-check fixture | balances 50, 46, 6 → order 24; with PO-104 in week 4: 50, 10, −30 → order 60 |
| Held-out forecast (792 forecast/actual pairs, 11 SKUs) | WAPE 13.8% vs 22.7% naive; bias −7.4%; 2 SKUs lose to naive |
| Supplier-message extraction, live Gemini run (labelled notes) | 12/12 clear notes exact, 15/15 invalid or malicious notes stopped, 0 unsafe proposals ([details](docs/ai-usage.md#evaluation)) |

## Limitations

Synthetic data; a deliberately simple policy (fixed safety stock, no MOQ, capacity or budget); weak forecasts for intermittent items; a small, hand-written AI evaluation set; free-tier AI limits. Full list: [docs/limitations.md](docs/limitations.md).

## Run locally

Requires Python 3.12+.

```bash
python -m venv .venv
# Windows: .venv\Scripts\activate    macOS/Linux: source .venv/bin/activate
pip install -r requirements-dev.txt
streamlit run app.py
python scripts/verify.py                     # lint, data reproduction, tests, independent check, AI eval
python scripts/browser_smoke.py http://localhost:8501   # optional; also works against the hosted URL
```

**Live AI (optional, free):** create a key in [Google AI Studio](https://aistudio.google.com/apikey), copy `.streamlit/secrets.toml.example` to `.streamlit/secrets.toml` and set `GEMINI_API_KEY` (git-ignored). Free-tier prompts may be used by Google to improve its products, which is acceptable here only because the data is synthetic.

**Your own data:** choose *Upload my CSVs*; headers must match `data/sample/`. Use de-identified test data only. Uploaded models stay in the current session. In Live AI mode the app asks for consent before any PO lines from uploaded files are sent to Gemini.

## Deployment

Streamlit Community Cloud, entry point `app.py`, branch `main`, Python 3.12. `GEMINI_API_KEY` is set in the app's Secrets. See [maintenance](docs/maintenance.md) for redeploys, key rotation and rollback.

## Future improvements

Croston/SBA for intermittent items (as a separately held-out experiment), service-level-based safety stock, MOQ and budget constraints, multi-echelon supply, and supplier messages from e-mail or EDI instead of copy-paste.

## Documentation

[Methodology](docs/methodology.md) · [AI usage](docs/ai-usage.md) · [Validation report](docs/validation-report.md) · [Decision log](docs/decision-log.md) · [Data dictionary](docs/data-dictionary.md) · [Limitations](docs/limitations.md) · [Maintenance](docs/maintenance.md)

## License

MIT. Built with Python, pandas, Streamlit, Plotly, Pydantic and openpyxl, with AI assistance as described in [docs/ai-usage.md](docs/ai-usage.md).
