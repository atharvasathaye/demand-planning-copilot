# Demand Planning Copilot

[Open the app](https://demand-planning-copilot.streamlit.app/) · [View the walkthrough](https://atharvasathaye.github.io/demand-planning-copilot/) · [Check the calculations](docs/validation-report.md)

I built this to answer a question a planner faces when a supplier changes a delivery date. Can the order wait until next week, or do we need to buy more today?

The example uses synthetic data for 12 home and garden products. In the app, choose **Try a supplier delay**, then **Extract proposal**. Check the dates against the supplier’s message before confirming PO-2011.

![Inventory projection for the delayed delivery and the proposed order](docs/screenshots/04_impact.png)

## Why order six cases?

The supplier moves 40 storage boxes from week 2 to week 6. That changes the week 4 projection, when a new order placed today could arrive.

| Week 4 closing inventory | Boxes |
|---|---:|
| Original delivery schedule | 56 |
| After the delay | 16 |
| Safety stock target | 40 |
| Shortfall | 24 |

Six cases of four cover the shortfall. That adds $1,488 to the proposed purchases, bringing the weekly total to $6,333. The chart still dips below zero in week 7 because it only includes this week’s recommendation. The planner would review demand again next week.

## What I chose to automate

A language model reads the supplier message. Python checks the order number, quantity, dates and quoted evidence against the order records. A planner approves the change before the app recalculates inventory. The app never places a purchase order.

Try **Ambiguous PO** to see where the workflow stops for clarification. The default demo replays recorded model responses. [Live Gemini setup and evaluation](docs/ai-usage.md) are optional.

## Forecast accuracy

I compared four-week and thirteen-week averages with demand in the same week last year. I selected a method for each product using earlier weeks and evaluated it on a separate holdout period.

Weighted absolute percentage error was 13.8% versus 22.7% for repeating last week’s demand. Two products did worse than that baseline. Forecasts ran 7.4% low overall, so I’d investigate underforecasting before using this on real orders.

[Forecast and inventory calculations](docs/methodology.md) · [Data dictionary](docs/data-dictionary.md) · [Limitations](docs/limitations.md)

## Run locally

Use Python 3.12 or 3.13. The sample data is included and the recorded demo works without a key.

~~~sh
python -m venv .venv
# Windows PowerShell
.venv\Scripts\Activate.ps1
# macOS or Linux
# source .venv/bin/activate
python -m pip install -r requirements-dev.txt
python -m streamlit run app.py
~~~

From the activated environment, run the tests and compare the Excel export with a separate implementation of the planning calculations.

~~~sh
python -m pytest -q
python scripts/independent_check.py data/sample --export
~~~

[Browser checks](docs/browser-checks.md) · [Deployment](docs/maintenance.md) · [MIT license](LICENSE)
