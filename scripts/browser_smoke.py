"""Browser smoke test (Playwright) against a running app.

  python scripts/browser_smoke.py [url] [chrome_path]

Exercises the recorded-demo flow end to end and saves screenshots to docs/screenshots/:
load, supplier delay (extract + confirm), workbook download (reopened and checked), suspicious note blocked,
vague note needs selection, reset, hand-check numbers, forecast accuracy tab, and a phone-width render.
"""
import io
import sys
from pathlib import Path

from openpyxl import load_workbook
from playwright.sync_api import sync_playwright

URL = sys.argv[1] if len(sys.argv) > 1 else "http://localhost:8501"
EXE = sys.argv[2] if len(sys.argv) > 2 else None
OUT = Path(__file__).resolve().parents[1] / "docs" / "screenshots"
OUT.mkdir(parents=True, exist_ok=True)
results = []


def step(name, ok):
    results.append((name, bool(ok)))
    print(("PASS " if ok else "FAIL ") + name)


def settle(page, ms=900):
    page.wait_for_timeout(ms)
    page.wait_for_function("() => !document.querySelector('[data-testid=\"stStatusWidget\"]')", timeout=90000)
    page.wait_for_timeout(600)


def has(page, text):
    return page.get_by_text(text).count() > 0


def top(page, text):
    page.get_by_text(text, exact=True).first.evaluate("e => e.scrollIntoView({block: 'start'})")
    page.wait_for_timeout(500)


def metric(page, label):
    m = page.get_by_test_id("stMetric").filter(has_text=label).first
    return m.get_by_test_id("stMetricValue").inner_text().strip()


with sync_playwright() as p:
    browser = p.chromium.launch(executable_path=EXE) if EXE else p.chromium.launch()
    page = browser.new_page(viewport={"width": 1440, "height": 900}, accept_downloads=True)
    page.goto(URL, timeout=120000)
    page.get_by_text("Item detail").wait_for(timeout=180000)
    settle(page)
    step("loads without login; synthetic disclosure visible", has(page, "Synthetic demo data") and has(page, "synthetic and fictional"))
    step("KPIs: 4 to act, $4,845 order value", metric(page, "Act this week") == "4" and metric(page, "Order value") == "$4,845")
    page.screenshot(path=str(OUT / "01_overview.png"))

    page.get_by_role("button", name="Supplier delay").click()
    settle(page)
    page.get_by_role("button", name="Extract proposal").click()
    settle(page)
    step("delay note extracted and validated", has(page, "VALIDATED IN PYTHON") and has(page, "PO-2011"))
    top(page, "Item detail")
    page.screenshot(path=str(OUT / "02_proposal.png"))
    page.get_by_role("button", name="Confirm change to PO-2011").click()
    settle(page)
    step("confirmed: order value $6,333, 5 to act", metric(page, "Order value") == "$6,333" and metric(page, "Act this week") == "5")
    step("before/after and AI explanation shown", has(page, "Impact on HG-001") and has(page, "AI-WRITTEN"))
    top(page, "Item detail")
    page.screenshot(path=str(OUT / "03_delay_impact.png"))

    with page.expect_download() as dl:
        page.get_by_role("button", name="Download Excel report").click()
    wb = load_workbook(io.BytesIO(Path(dl.value.path()).read_bytes()))
    ex = wb["Exceptions"]
    hdr = [c.value for c in ex[1]]
    orders = {r[0]: r[hdr.index("order_units")] for r in ex.iter_rows(min_row=2, values_only=True)}
    step("downloaded workbook: HG-001 order 24, scenario named", orders.get("HG-001") == 24 and
         any("PO-2011" in str(c.value) for row in wb["Summary"].iter_rows() for c in row))

    page.get_by_role("button", name="Suspicious message").click()
    settle(page)
    page.get_by_role("button", name="Extract proposal").click()
    settle(page)
    step("suspicious note blocked before the model", has(page, "not sent to the model"))
    top(page, "Item detail")
    page.screenshot(path=str(OUT / "04_blocked.png"))

    page.get_by_role("button", name="Vague message").click()
    settle(page)
    page.get_by_role("button", name="Extract proposal").click()
    settle(page)
    step("vague note asks the planner to choose", has(page, "Needs your decision"))

    page.get_by_role("button", name="Reset scenario").click()
    settle(page)
    step("reset returns to baseline", metric(page, "Order value") == "$4,845")

    page.get_by_text("Forecast accuracy").first.click()
    settle(page)
    step("forecast accuracy tab", has(page, "WAPE, selected methods"))
    page.screenshot(path=str(OUT / "05_forecast_accuracy.png"))

    page.get_by_text("Hand-check (2 SKUs)").click()
    settle(page)
    page.get_by_text("Plan", exact=True).first.click()
    page.get_by_role("button", name="Supplier delay (PO-104)").click()
    settle(page)
    page.get_by_role("button", name="Extract proposal").click()
    settle(page)
    page.get_by_role("button", name="Confirm change to PO-104").click()
    settle(page)
    step("hand-check: FX-01 order 24 -> 60", has(page, "60 u") and has(page, "24 u"))
    page.get_by_text("Data & audit trail").first.click()
    settle(page)
    page.screenshot(path=str(OUT / "06_audit_trail.png"), full_page=True)

    phone = browser.new_page(viewport={"width": 390, "height": 844})
    phone.goto(URL, timeout=120000)
    phone.get_by_text("Item detail").wait_for(timeout=180000)
    settle(phone)
    step("phone width renders KPIs and table", phone.get_by_test_id("stMetric").count() >= 5 and phone.get_by_test_id("stDataFrame").count() >= 1)
    phone.screenshot(path=str(OUT / "07_phone.png"))
    browser.close()

failed = [n for n, ok in results if not ok]
print(f"{len(results) - len(failed)}/{len(results)} browser checks passed")
sys.exit(1 if failed else 0)
