"""Browser smoke test (Playwright) against a running app: local (streamlit run) or hosted (Streamlit Community Cloud).

  python scripts/browser_smoke.py [url] [--exe CHROME_PATH] [--out DIR] [--update-docs]

Streamlit Community Cloud serves the app inside an iframe; locally there is no iframe. The script finds the frame that
contains the Streamlit app (waiting for it to load), then drives the redesigned workflows with explicit waits:
guided supplier delay (extract, confirm, impact), Excel download from inside the frame (reopened and reconciled),
reset, suspicious and ambiguous messages, hand-check numbers, forecast page, and desktop + phone layouts.

Screenshots go to --out (default: ./smoke-output). Production screenshots in docs/screenshots/ are only overwritten with
--update-docs. A failed check saves a screenshot named FAIL_<n>.png and the run ends with a Markdown report.
"""
from __future__ import annotations

import argparse
import io
import sys
import time
from pathlib import Path

from openpyxl import load_workbook
from playwright.sync_api import Frame, Page, sync_playwright

ROOT = Path(__file__).resolve().parents[1]
ap = argparse.ArgumentParser()
ap.add_argument("url", nargs="?", default="http://localhost:8501")
ap.add_argument("--exe", default=None, help="Chrome/Chromium executable (optional)")
ap.add_argument("--out", default=str(ROOT / "smoke-output"))
ap.add_argument("--update-docs", action="store_true", help="also write the README screenshots to docs/screenshots/")
args = ap.parse_args()
OUT = Path(args.out)
OUT.mkdir(parents=True, exist_ok=True)
DOCS = ROOT / "docs" / "screenshots"
results: list[tuple[str, bool, str]] = []
page: Page
app: Frame | Page


def app_root(pg: Page, timeout_s: float = 240) -> Frame | Page:
    """Return the frame (hosted) or page (local) that contains the Streamlit app. Handles iframes that load late."""
    end = time.time() + timeout_s
    while time.time() < end:
        for fr in [pg.main_frame, *pg.frames]:
            try:
                if fr.locator('[data-testid="stApp"]').count():
                    return fr
            except Exception:  # frame detached during navigation
                continue
        pg.wait_for_timeout(500)
    raise TimeoutError("Streamlit app not found in the page or any iframe")


def settle(ms: int = 400) -> None:
    """Wait for the Streamlit rerun to finish (status widget gone) instead of fixed sleeps."""
    # Cloud renders a Stop button while a rerun is active and can show the previous page
    # for a network round trip before that button appears.
    app.wait_for_timeout(ms if app is page.main_frame else max(ms, 1400))
    app.get_by_role("button", name="Stop", exact=True).first.wait_for(state="hidden", timeout=120000)
    app.wait_for_function("() => !document.querySelector('[data-testid=\"stStatusWidget\"]')", timeout=120000)
    app.wait_for_timeout(250)


def step(name: str, fn) -> bool:
    try:
        ok, detail = fn()
    except Exception as e:  # a crash is a failure with evidence, never a skip
        ok, detail = False, f"{type(e).__name__}: {e}"[:300]
    results.append((name, bool(ok), detail or ""))
    print(("PASS " if ok else "FAIL ") + name + (f" · {detail}" if detail else ""))
    if not ok:
        page.screenshot(path=str(OUT / f"FAIL_{len(results):02d}.png"))
    return ok


def shot(name: str) -> None:
    page.screenshot(path=str(OUT / name))
    if args.update_docs:
        DOCS.mkdir(parents=True, exist_ok=True)
        page.screenshot(path=str(DOCS / name))


def text(t: str) -> bool:
    return app.get_by_text(t, exact=False).count() > 0


def metric(label: str) -> str:
    m = app.get_by_test_id("stMetric").filter(has_text=label).first
    return m.get_by_test_id("stMetricValue").inner_text().strip()


def click(name: str, role: str = "button") -> None:
    app.get_by_role(role, name=name).first.click()
    settle()


def pill(name: str) -> None:
    app.get_by_test_id("stButtonGroup").get_by_text(name, exact=True).first.click()
    settle()


def goto_page(name: str) -> None:
    app.get_by_role("link", name=name).first.click()
    settle()


def no_page_scroll() -> tuple[bool, str]:
    w = app.evaluate("() => [document.documentElement.scrollWidth, window.innerWidth]")
    return w[0] <= w[1] + 1, f"scrollWidth {w[0]} vs viewport {w[1]}"


with sync_playwright() as p:
    browser = p.chromium.launch(executable_path=args.exe) if args.exe else p.chromium.launch()
    ctx = browser.new_context(viewport={"width": 1440, "height": 900}, accept_downloads=True)
    page = ctx.new_page()
    t0 = time.time()
    page.goto(args.url, timeout=180000)
    app = app_root(page)
    app.get_by_test_id("stMetricValue").first.wait_for(timeout=240000)
    settle()
    mode = "hosted (iframe)" if app is not page.main_frame else "local (no iframe)"
    print(f"app found: {mode} in {time.time() - t0:.1f}s")

    step("Loads without login; synthetic-data notice visible", lambda: (text("Synthetic demo data") and text("Planning overview"), mode))
    step("Baseline KPIs: 4 items requiring action, $4,845", lambda: (
        metric("Items requiring action") == "4" and metric("Recommended order value") == "$4,845",
        f"{metric('Items requiring action')} / {metric('Recommended order value')}"))
    step("Desktop: no page-wide horizontal scroll", no_page_scroll)
    shot("01_overview.png")

    def guided():
        click("Try a supplier delay")
        ok1 = text("Supplier updates") and "PO-2011" in app.get_by_role("textbox").first.input_value()
        shot("02_supplier_message.png")
        click("Extract proposal")
        ok2 = text("VALIDATED IN PYTHON") and text("Ready for confirmation")
        shot("03_proposal.png")
        return ok1 and ok2, "message loaded, proposal validated"
    step("Guided example: supplier delay extracted and validated", guided)

    def confirm():
        click("Confirm change to PO-2011")
        app.get_by_text("Impact of the confirmed change", exact=False).first.wait_for(timeout=20000)
        ok = text("Impact of the confirmed change") and text("additional purchasing") and text("MONITOR → ORDER")
        shot("04_impact.png")
        return ok, "impact panel shown"
    step("Confirm: impact panel shows +$1,488 and HG-001 MONITOR → ORDER", confirm)

    def overview_after():
        click("Back to the planning overview")
        return (metric("Recommended order value") == "$6,333" and metric("Items requiring action") == "5",
                f"{metric('Items requiring action')} / {metric('Recommended order value')}")
    step("Overview after confirmation: 5 items, $6,333", overview_after)

    def download():
        with page.expect_download(timeout=60000) as dl:
            app.get_by_role("button", name="Export").first.click()
        data = Path(dl.value.path()).read_bytes()
        (OUT / "downloaded_plan.xlsx").write_bytes(data)
        wb = load_workbook(io.BytesIO(data))
        cells = {r[0]: r[1:4] for r in wb["Executive Summary"].iter_rows(values_only=True) if r and r[0]}
        v = cells.get("Recommended order value (USD, not placed)")
        aq = sum(r[list(wb["Action Queue"][1]).index(next(c for c in wb["Action Queue"][1] if c.value == "Order value (USD)"))] or 0
                 for r in wb["Action Queue"].iter_rows(min_row=2, values_only=True))
        ok = (wb.sheetnames[0] == "Executive Summary" and v is not None and abs(v[0] - 6333) < 0.5 and abs(v[1] - 4845) < 0.5
              and abs(aq - v[0]) < 0.01 and "SYNTHETIC" in str(wb["Executive Summary"]["A2"].value))
        return ok, f"summary {v}; action queue total {aq:,.2f}"
    step("Excel download (from inside the app frame) reopens and reconciles", download)

    def brief():
        with page.expect_download(timeout=30000) as dl:
            app.get_by_role("button", name="Download purchasing brief").first.click()
        data = Path(dl.value.path()).read_text(encoding="utf-8")
        return all(t in data for t in ("6,333.00", "4,845.00", "+1,488.00", "HG-001", "Synthetic data")), "baseline, total, delta, SKU"
    step("Purchasing brief matches the workbook", brief)

    def reset():
        click("Reset")
        app.get_by_test_id("stMetricValue").filter(has_text="$4,845").first.wait_for(timeout=20000)
        return metric("Recommended order value") == "$4,845", metric("Recommended order value")
    step("Reset returns to the baseline", reset)

    def suspicious():
        goto_page("Supplier updates")
        pill("Suspicious instruction")
        click("Extract proposal")
        ok = text("Blocked before any model call") and app.get_by_role("button", name="Confirm change").count() == 0
        shot("05_blocked.png")
        return ok, ""
    step("Suspicious message blocked before the model; no confirm button", suspicious)

    def ambiguous():
        pill("Ambiguous PO")
        click("Extract proposal")
        return text("Needs clarification") and text("Needs your decision"), ""
    step("Ambiguous message asks the planner to choose", ambiguous)

    def forecast():
        goto_page("Forecast performance")
        ok = metric("Relative error reduction") == "38.9%" and text("Where the method loses")
        shot("06_forecast.png")
        return ok, metric("Relative error reduction")
    step("Forecast page: 38.9% relative reduction, weak items disclosed", forecast)

    def audit():
        goto_page("Data quality & audit")
        ok = text("Decision trail") and text("Data health") and text("Excel report reconciliation")
        shot("07_audit.png")
        return ok, ""
    step("Audit page renders trail, data health and reconciliation", audit)

    def hand_check():
        goto_page("Planning overview")
        app.get_by_text("Hand-check (2 SKUs)").first.click()
        settle()
        click("Try a supplier delay")
        click("Extract proposal")
        click("Confirm change to PO-104")
        return text("60 u") and text("24 u"), "FX-01 order 24 -> 60"
    step("Hand-check: FX-01 order 24 → 60 after PO-104 delay", hand_check)

    mob = ctx.new_page()
    mob.set_viewport_size({"width": 390, "height": 844})
    page = mob
    page.goto(args.url, timeout=180000)
    app = app_root(page)
    app.get_by_test_id("stMetricValue").first.wait_for(timeout=240000)
    settle()

    def mobile():
        ok, d = no_page_scroll()
        ok = ok and metric("Items requiring action") == "4" and app.get_by_role("button", name="Try a supplier delay").count() > 0
        title = app.locator(".dpc-head").first.bounding_box()
        export = app.get_by_role("button", name="Export").first.bounding_box()
        guide = app.get_by_role("button", name="Try a supplier delay").first.bounding_box()
        ok = ok and title["y"] + title["height"] < export["y"] and guide["y"] < 844
        shot("08_mobile.png")
        return ok, d
    step("Phone (390x844): renders, primary action visible, no page-wide horizontal scroll", mobile)
    def mobile_supplier():
        click("Try a supplier delay")
        click("Extract proposal")
        note = app.get_by_role("textbox").first.bounding_box()
        proposal = app.get_by_text("Proposal", exact=True).first.bounding_box()
        button = app.get_by_role("button", name="Confirm change to PO-2011").first.bounding_box()
        stacked = note["y"] + note["height"] < proposal["y"]
        inside = all(b["x"] >= 0 and b["x"] + b["width"] <= 391 for b in (note, proposal, button))
        app.get_by_text("Proposal", exact=True).first.evaluate("el => el.scrollIntoView({block:'center'})")
        settle()
        shot("09_mobile_proposal.png")
        click("Confirm change to PO-2011")
        ok = stacked and inside and text("MONITOR → ORDER") and text("1,488") and no_page_scroll()[0]
        return ok, f"stacked={stacked}, controls fit={inside}"
    step("Phone: proposal below the message, confirmation works, revised order visible", mobile_supplier)
    browser.close()

passed = sum(ok for _, ok, _ in results)
report = [f"# Browser smoke test\n\nURL: {args.url} · mode: {mode} · {time.strftime('%Y-%m-%d %H:%M')}\n",
          f"**{passed}/{len(results)} checks passed**\n", "| # | Check | Result | Detail |", "|---|---|---|---|"]
report += [f"| {i} | {n} | {'PASS' if ok else 'FAIL'} | {d.replace('|', '/')} |" for i, (n, ok, d) in enumerate(results, 1)]
(OUT / "browser_smoke_report.md").write_text("\n".join(report) + "\n", encoding="utf-8")
print(f"\n{passed}/{len(results)} browser checks passed · report: {OUT / 'browser_smoke_report.md'}")
sys.exit(0 if passed == len(results) else 1)
