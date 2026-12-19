"""Excel workbook export + programmatic reconciliation after reopening.

Sheet 1 is an Executive Summary a planner can read without the app. The other sheets are flat tables (one header row,
frozen, filterable) with business column names; raw numbers keep number formats so they stay usable in Excel.
"""
from __future__ import annotations

import io
from datetime import date

import pandas as pd
from openpyxl import load_workbook
from openpyxl.formatting.rule import FormulaRule
from openpyxl.styles import Alignment, Border, Font, PatternFill, Side
from openpyxl.utils import get_column_letter

from . import config as C
from . import theme as T
from .pipeline import ModelResults, PlanResult

FORMULA_PREFIX = ("=", "+", "-", "@", "\t", "\r")
SUMMARY = "Executive Summary"
SHEETS = [SUMMARY, "Action Queue", "Inventory Projection", "Forecast", "Confirmed Receipts", "Assumptions", "Data Checks"]
DATA_SHEETS = SHEETS[1:]

ASSUMPTIONS = [
    ("Data", "Synthetic, fictional data generated with seed 42. Not company or client data."),
    ("Planning date", f"{C.PLANNING_DATE} (Monday). Weeks are Monday-start (Mon-Sun); week 1 starts on the planning date."),
    ("History", f"{C.HISTORY_WEEKS} complete observed weeks before the planning date. Future weeks 1-{C.HORIZON} are plans/forecasts."),
    ("Demand target", "demand_units = synthetic unconstrained demand. units_sold is constrained in stockout weeks and is never used as demand."),
    ("Promotions", "planned_lift_pct 20 = +20 percent. Historical promo weeks normalized by the known lift; planned lift applied once to the baseline."),
    ("Rounding", "Forecast units rounded once, half-up, floored at zero. Orders rounded UP to case pack."),
    ("Balance", "Start = on_hand - reserved. Confirmed receipts arrive at the start of their week; forecast is subtracted; negatives carry as backorder."),
    ("Receipts", "Only confirmed, outstanding lines with ETA in weeks 1-8 count. Canceled/received/unconfirmed excluded; overdue lines flagged, not assumed."),
    ("Order rule", "Order placed now arrives start of week L+1. Order = max(0, safety - projected close at L+1), rounded up to case pack. Later weeks reviewed weekly."),
    ("Expedite", "A projected stockout before week L+1 cannot be fixed by a regular order: flagged for expedite/transfer."),
    ("Backlog", "Projected backlog = single worst week (never summed across weeks)."),
    ("Errors", "WAPE, bias and MAPE are fractions in data and shown as percent. Bias positive = over-forecast. OTIF not computed (no order-level delivery evidence)."),
    ("No orders placed", "This tool proposes quantities only. Order value = units x unit cost; it is not a saving and nothing is committed."),
] + [(f"Status: {k}", v) for k, v in T.STATUS_DEFINITIONS.items()]

LIMITATIONS = [
    "Synthetic data from a generator: results show how the method behaves, not real business outcomes.",
    "Fixed safety stock per SKU; no MOQ, capacity, budget or supplier lead-time variability.",
    "Forecasts for intermittent items are weak (two SKUs lose to a naive forecast in the held-out test).",
    "Order value is purchasing that would be committed, not a saving or avoided loss.",
]

# Business column names for the data sheets (engine column -> header)
COLS = {
    "Action Queue": {"sku": "SKU", "product": "Product", "category": "Category", "action": "Action", "order_units": "Order qty (units)",
                     "order_spend_usd": "Order value (USD)", "first_stockout_week": "Runs out (week)",
                     "first_safety_breach_week": "Below safety (week)", "peak_backlog_units": "Backorder risk before arrival (units)",
                     "peak_backlog_horizon_units": "Backorder risk, 8 weeks no order (units)", "lead_weeks": "Lead time (weeks)",
                     "arrival_week": "Order arrives (week)", "close_at_arrival": "Projected stock at arrival (units)",
                     "safety_units": "Safety stock (units)", "case_pack": "Case pack", "raw_need_units": "Need before rounding (units)",
                     "reason": "Calculation", "notes": "Notes"},
    "Inventory Projection": {"sku": "SKU", "plan_week": "Week", "week": "Week starting", "opening_balance": "Opening stock (units)",
                             "confirmed_receipts": "Confirmed receipts (units)", "forecast_units": "Forecast (units)",
                             "closing_balance": "Closing stock (units)", "projected_backlog": "Projected backorder (units)",
                             "below_safety": "Below safety stock", "proposed_order_receipt": "Recommended order receipt (units)",
                             "closing_with_order": "Closing stock with order (units)"},
    "Forecast": {"sku": "SKU", "plan_week": "Week", "week": "Week starting", "method": "Method", "baseline": "Baseline (units)",
                 "lift_pct": "Promotion lift (%)", "forecast_units": "Forecast (units)"},
    "Confirmed Receipts": {"sku": "SKU", "plan_week": "Week", "receipt_units": "Receipt (units)", "po_lines": "PO lines"},
    "Assumptions": {"topic": "Topic", "assumption": "Assumption"},
    "Data Checks": {"check": "Check", "status": "Result", "detail": "Detail"},
}
MONEY = '"$"#,##0.00'
INT = "#,##0"


def sanitize_cell(v):
    if isinstance(v, str) and v.startswith(FORMULA_PREFIX):
        return "'" + v
    if isinstance(v, date):
        return v.isoformat()
    return v


def _clean(df: pd.DataFrame) -> pd.DataFrame:
    out = df.copy()
    for c in out.columns:
        if pd.api.types.is_object_dtype(out[c]) or pd.api.types.is_string_dtype(out[c]):
            out[c] = out[c].map(sanitize_cell)
    return out


def _counts(ex: pd.DataFrame) -> dict:
    a = ex["action"]
    return {"action": int(a.isin(["EXPEDITE", "ORDER"]).sum()), "expedite": int((a == "EXPEDITE").sum()), "order": int((a == "ORDER").sum()),
            "review": int((a == "MANUAL REVIEW").sum()), "monitor": int((a == "MONITOR").sum()), "healthy": int((a == "OK").sum()),
            "orders": int((ex["order_units"] > 0).sum()), "units": int(ex["order_units"].sum()),
            "value": round(float(ex["order_spend_usd"].sum()), 2)}


def summary_rows(plan: PlanResult, base_plan: PlanResult | None, models: ModelResults, dataset: str,
                 scenario_labels: list[str]) -> list[tuple]:
    """(section, item, value, baseline, change) rows for the Executive Summary. Values are Python results, never typed in."""
    ex = plan.exceptions
    k = _counts(ex)
    b = _counts(base_plan.exceptions) if base_plan is not None and scenario_labels else None
    rows: list[tuple] = [
        ("Plan", "Planning week starting", str(C.PLANNING_DATE), None, None),
        ("Plan", "Dataset", dataset, None, None),
        ("Plan", "Data", "SYNTHETIC DEMO DATA - fictional, not company data", None, None),
        ("Plan", "Scenario", "; ".join(scenario_labels) if scenario_labels else "Baseline (no supplier changes)", None, None),
        ("Plan", "SKUs planned", len(ex), None, None),
    ]
    for item, key in [("Items requiring action (expedite or order)", "action"), ("Projected stockouts (expedite)", "expedite"),
                      ("Order", "order"), ("Manual review", "review"), ("Monitor", "monitor"), ("Healthy", "healthy"),
                      ("Replenishment orders", "orders"), ("Recommended order quantity (units)", "units"),
                      ("Recommended order value (USD, not placed)", "value")]:
        sec = "Purchasing" if key in ("orders", "units", "value") else "Exceptions"
        rows.append((sec, item, k[key], b[key] if b else None, (round(k[key] - b[key], 2) if b else None)))
    if models.pooled:
        p = models.pooled
        rows += [("Forecast", "WAPE, selected methods (held-out weeks)", round(p["selected"].wape, 4), None, None),
                 ("Forecast", "WAPE, naive last week", round(p["naive_last"].wape, 4), None, None),
                 ("Forecast", "Bias (negative = under-forecast)", round(p["selected"].bias, 4), None, None)]
    return rows


def build_frames(plan: PlanResult, models: ModelResults, dataset: str, bundle_issues: pd.DataFrame,
                 scenario_labels: list[str], base_plan: PlanResult | None = None, categories: dict | None = None,
                 *, uploaded: bool = False) -> dict[str, pd.DataFrame]:
    ex = plan.exceptions.copy()
    ex["category"] = ex["sku"].map(categories or {}).fillna("")
    ex["action"] = ex["action"].map(T.action_label)
    validation = pd.DataFrame(plan.checks)
    if len(bundle_issues):
        bi = bundle_issues.rename(columns={"code": "check", "severity": "status", "message": "detail"})
        validation = pd.concat([validation, bi[["check", "status", "detail"]]], ignore_index=True)
    if models.test_eval is not None:
        te = models.test_eval
        validation = pd.concat([validation, pd.DataFrame([{
            "check": f"Held-out WAPE {r.sku} ({r.selected_method})", "status": "INFO",
            "detail": f"selected {r.sel_wape:.3f} vs naive_last {r.naive_wape:.3f} (fractions); bias {r.sel_bias:+.3f}; pairs {r.pairs}"}
            for r in te.itertuples() if r.sel_wape is not None])], ignore_index=True)
    proj = plan.projections
    frames = {
        SUMMARY: pd.DataFrame(summary_rows(plan, base_plan, models, dataset, scenario_labels),
                              columns=["section", "item", "value", "baseline", "change"]),
        "Action Queue": ex[list(COLS["Action Queue"])],
        "Inventory Projection": proj[list(COLS["Inventory Projection"])],
        "Forecast": plan.forecast[list(COLS["Forecast"])].round({"baseline": 3}),
        "Confirmed Receipts": plan.receipts[list(COLS["Confirmed Receipts"])],
        "Assumptions": pd.DataFrame(ASSUMPTIONS, columns=["topic", "assumption"]),
        "Data Checks": validation[["check", "status", "detail"]],
    }
    if uploaded:
        frames[SUMMARY].loc[frames[SUMMARY]["item"] == "Data", "value"] = "UPLOADED DATA - check source inputs before use"
        assumptions = frames["Assumptions"]
        assumptions.loc[assumptions["topic"] == "Data", "assumption"] = "Planner-provided CSVs."
        assumptions.loc[assumptions["topic"] == "Demand target", "assumption"] = "demand_units must represent unconstrained demand."
    frames["_priority"] = ex[ex["action"].isin(["EXPEDITE", "ORDER"])][["sku", "product", "action", "order_units", "order_spend_usd",
                                                                         "first_stockout_week", "first_safety_breach_week"]]
    return frames


_HDR_FILL = PatternFill("solid", fgColor="13263D")
_HDR_FONT = Font(bold=True, color="FFFFFF")
_THIN = Side(style="thin", color="DCE3EC")


def _write_summary(ws, frames: dict[str, pd.DataFrame]) -> None:
    s = frames[SUMMARY]
    ws["A1"] = "Demand Planning Copilot - Replenishment plan"
    ws["A1"].font = Font(bold=True, size=16, color="13263D")
    ws["A2"] = s.loc[s["item"] == "Data", "value"].iloc[0]
    ws["A2"].font = Font(bold=True, color="A65B00")
    r = 4
    scen = s.loc[s["item"] == "Scenario", "value"].iloc[0]
    has_base = s["baseline"].notna().any()
    for section in ["Plan", "Exceptions", "Purchasing", "Forecast"]:
        part = s[s["section"] == section]
        if part.empty:
            continue
        ws.cell(r, 1, section.upper()).font = Font(bold=True, color="52647A", size=10)
        if has_base and section in ("Exceptions", "Purchasing"):
            for j, h in enumerate(["Current plan", "Baseline", "Change"], 2):
                c = ws.cell(r, j, h)
                c.font = Font(bold=True, color="52647A", size=10)
                c.alignment = Alignment(horizontal="right")
        r += 1
        for row in part.itertuples():
            ws.cell(r, 1, sanitize_cell(row.item))
            v = ws.cell(r, 2, sanitize_cell(row.value))
            if isinstance(row.value, (int, float)):
                v.number_format = MONEY if "USD" in row.item else ("0.0%" if section == "Forecast" else INT)
                v.alignment = Alignment(horizontal="right")
            if has_base and row.baseline is not None and not pd.isna(row.baseline):
                fmt = MONEY if "USD" in row.item else INT
                ws.cell(r, 3, row.baseline).number_format = fmt
                ch = ws.cell(r, 4, row.change)
                ch.number_format = ("+" + fmt + ";-" + fmt + ";0")
                if row.change:
                    ch.font = Font(bold=True, color="2459D3")
            for j in range(1, 5):
                ws.cell(r, j).border = Border(bottom=_THIN)
            r += 1
        r += 1
    pr = frames["_priority"]
    ws.cell(r, 1, "HIGHEST-PRIORITY ACTIONS").font = Font(bold=True, color="52647A", size=10)
    r += 1
    hdr = ["SKU", "Product", "Action", "Order qty (units)", "Order value (USD)", "Runs out (week)", "Below safety (week)"]
    for j, h in enumerate(hdr, 1):
        c = ws.cell(r, j, h)
        c.font, c.fill = _HDR_FONT, _HDR_FILL
    r += 1
    if pr.empty:
        ws.cell(r, 1, "No item needs an order or expedite this week.")
        r += 1
    for row in pr.itertuples(index=False):
        vals = list(row)
        for j, v in enumerate(vals, 1):
            c = ws.cell(r, j, None if (isinstance(v, float) and pd.isna(v)) else sanitize_cell(v))
            if j == 4:
                c.number_format = INT
            if j == 5:
                c.number_format = MONEY
        bg, fg = T.STATUS.get(row.action, ("FFFFFF", "172B4D"))
        ws.cell(r, 3).fill = PatternFill("solid", fgColor=bg.lstrip("#"))
        ws.cell(r, 3).font = Font(bold=True, color=fg.lstrip("#"))
        r += 1
    r += 1
    ws.cell(r, 1, "IMPORTANT LIMITATIONS").font = Font(bold=True, color="52647A", size=10)
    r += 1
    limits = LIMITATIONS
    if ws["A2"].value.startswith("UPLOADED"):
        limits = [LIMITATIONS[1], "Check forecast performance against your own history.", LIMITATIONS[3]]
    for lim in limits:
        ws.cell(r, 1, "- " + lim)
        r += 1
    ws.cell(r + 1, 1, f"Scenario: {scen}").font = Font(italic=True, color="52647A")
    for col, w in zip("ABCDEFG", [46, 26, 14, 16, 18, 16, 18], strict=True):
        ws.column_dimensions[col].width = w
    ws.sheet_view.showGridLines = False


def to_xlsx(frames: dict[str, pd.DataFrame]) -> bytes:
    buf = io.BytesIO()
    with pd.ExcelWriter(buf, engine="openpyxl") as xw:
        pd.DataFrame().to_excel(xw, sheet_name=SUMMARY, index=False)
        _write_summary(xw.sheets[SUMMARY], frames)
        for name in DATA_SHEETS:
            df = _clean(frames[name]).rename(columns=COLS[name])
            df.to_excel(xw, sheet_name=name, index=False)
            ws = xw.sheets[name]
            ws.freeze_panes = "A2"
            ws.auto_filter.ref = ws.dimensions
            for cell in ws[1]:
                cell.font, cell.fill = _HDR_FONT, _HDR_FILL
                cell.alignment = Alignment(wrap_text=True, vertical="center")
            ws.row_dimensions[1].height = 32
            for i, col in enumerate(df.columns, 1):
                letter = get_column_letter(i)
                width = max([min(len(str(col)), 22)] + [len(str(v)) for v in df[col].head(200)]) + 2
                ws.column_dimensions[letter].width = min(60, max(10, width))
                fmt = MONEY if "USD" in col else (INT if "(units)" in col else None)
                if fmt:
                    for (c,) in ws.iter_rows(min_row=2, min_col=i, max_col=i):
                        c.number_format = fmt
            if name == "Action Queue":
                last = ws.max_row
                col = get_column_letter(list(df.columns).index("Action") + 1)
                for label, (bg, fg) in T.STATUS.items():
                    ws.conditional_formatting.add(f"{col}2:{col}{last}", FormulaRule(
                        formula=[f'{col}2="{label}"'], fill=PatternFill("solid", fgColor=bg.lstrip("#")),
                        font=Font(bold=True, color=fg.lstrip("#"))))
            if name == "Inventory Projection" and "Closing stock (units)" in df.columns:
                col = get_column_letter(list(df.columns).index("Closing stock (units)") + 1)
                ws.conditional_formatting.add(f"{col}2:{col}{ws.max_row}", FormulaRule(
                    formula=[f"{col}2<0"], font=Font(bold=True, color="BF3030")))
    return buf.getvalue()


def reconcile(xlsx: bytes, frames: dict[str, pd.DataFrame]) -> list[dict]:
    """Reopen the workbook and compare structure, row counts, key totals and summary figures with the in-memory results."""
    wb = load_workbook(io.BytesIO(xlsx), read_only=False)
    res = []

    def chk(name, ok, detail):
        res.append({"check": name, "status": "PASS" if ok else "FAIL", "detail": detail})

    chk("All sheets present, summary first", wb.sheetnames == SHEETS, ", ".join(wb.sheetnames))
    for s in DATA_SHEETS:
        chk(f"{s}: header frozen and filterable", wb[s].freeze_panes == "A2" and bool(wb[s].auto_filter.ref), str(wb[s].freeze_panes))
        chk(f"{s}: row count", wb[s].max_row - 1 == len(frames[s]), f"{wb[s].max_row - 1} vs {len(frames[s])}")
    back = {s: pd.read_excel(io.BytesIO(xlsx), sheet_name=s) for s in ("Forecast", "Inventory Projection", "Confirmed Receipts", "Action Queue")}
    pairs = [("Forecast", "forecast_units"), ("Inventory Projection", "closing_balance"), ("Inventory Projection", "confirmed_receipts"),
             ("Confirmed Receipts", "receipt_units"), ("Action Queue", "order_units"), ("Action Queue", "order_spend_usd")]
    for s, c in pairs:
        a = float(pd.to_numeric(back[s][COLS[s][c]], errors="coerce").fillna(0).sum())
        b = float(pd.to_numeric(frames[s][c], errors="coerce").fillna(0).sum())
        chk(f"{s}: {COLS[s][c]} total", abs(a - b) < 1e-6, f"{a:g} vs {b:g}")
    ws = wb[SUMMARY]
    cells = {ws.cell(r, 1).value: ws.cell(r, 2).value for r in range(1, ws.max_row + 1)}
    aq = frames["Action Queue"]
    expect = {"Recommended order value (USD, not placed)": round(float(aq["order_spend_usd"].sum()), 2),
              "Recommended order quantity (units)": int(aq["order_units"].sum()),
              "Items requiring action (expedite or order)": int(aq["action"].isin(["EXPEDITE", "ORDER"]).sum()),
              "Replenishment orders": int((aq["order_units"] > 0).sum())}
    for item, v in expect.items():
        got = cells.get(item)
        chk(f"Summary: {item}", got is not None and abs(float(got) - v) < 0.005, f"{got} vs {v}")
    expected = frames[SUMMARY].loc[frames[SUMMARY]["item"] == "Data", "value"].iloc[0]
    chk("Summary: data source notice", ws["A2"].value == expected, str(ws["A2"].value))
    formula_cells = [f"{w.title}!{c.coordinate}" for w in wb.worksheets for row in w.iter_rows() for c in row
                     if isinstance(c.value, str) and c.value.startswith("=")]
    chk("No formula-like text cells", not formula_cells, ", ".join(formula_cells[:5]) or "none")
    return res
