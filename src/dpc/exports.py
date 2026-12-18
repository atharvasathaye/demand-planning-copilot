"""Excel workbook export + programmatic reconciliation after reopening."""
from __future__ import annotations

import io
from datetime import date

import pandas as pd
from openpyxl import load_workbook
from openpyxl.styles import Font, PatternFill
from openpyxl.utils import get_column_letter

from . import config as C
from .pipeline import ModelResults, PlanResult

FORMULA_PREFIX = ("=", "+", "-", "@", "\t", "\r")
SHEETS = ["Summary", "Forecast", "Projected_Inventory", "Confirmed_Receipts", "Exceptions", "Assumptions", "Validation"]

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
    ("No orders placed", "This tool proposes quantities only. Spend = units x unit cost, shown separately and not committed."),
]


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


def build_frames(plan: PlanResult, models: ModelResults, dataset: str, bundle_issues: pd.DataFrame,
                 scenario_labels: list[str]) -> dict[str, pd.DataFrame]:
    ex = plan.exceptions
    summary = pd.DataFrame([
        ("Dataset", dataset), ("Planning date", str(C.PLANNING_DATE)), ("Data", "SYNTHETIC - fictional"),
        ("Scenario changes", "; ".join(scenario_labels) or "none (baseline)"),
        ("SKUs", len(ex)), ("Expedite", int((ex["action"] == "EXPEDITE").sum())),
        ("Order", int((ex["action"] == "ORDER").sum())), ("Manual review", int((ex["action"] == "MANUAL REVIEW").sum())),
        ("Total proposed order units", int(ex["order_units"].sum())),
        ("Total proposed order value USD (not placed)", round(float(ex["order_spend_usd"].sum()), 2)),
    ], columns=["item", "value"])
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
    ex_cols = ["sku", "product", "action", "first_stockout_week", "first_safety_breach_week", "peak_backlog_units",
               "peak_backlog_horizon_units", "lead_weeks", "arrival_week", "close_at_arrival", "safety_units", "case_pack",
               "raw_need_units", "order_units", "order_spend_usd", "reason", "notes"]
    return {
        "Summary": summary,
        "Forecast": plan.forecast[["sku", "plan_week", "week", "method", "baseline", "lift_pct", "forecast_units"]].round({"baseline": 3}),
        "Projected_Inventory": plan.projections,
        "Confirmed_Receipts": plan.receipts.rename(columns={"plan_week": "plan_week"}),
        "Exceptions": ex[ex_cols],
        "Assumptions": pd.DataFrame(ASSUMPTIONS, columns=["topic", "assumption"]),
        "Validation": validation,
    }


def to_xlsx(frames: dict[str, pd.DataFrame]) -> bytes:
    buf = io.BytesIO()
    with pd.ExcelWriter(buf, engine="openpyxl") as xw:
        for name in SHEETS:
            _clean(frames[name]).to_excel(xw, sheet_name=name, index=False)
            ws = xw.sheets[name]
            ws.freeze_panes = "A2"
            for cell in ws[1]:
                cell.font = Font(bold=True)
                cell.fill = PatternFill("solid", fgColor="DDE7F0")
            for i, col in enumerate(frames[name].columns, 1):
                width = max([len(str(col))] + [len(str(v)) for v in frames[name][col].head(200)]) + 2
                ws.column_dimensions[get_column_letter(i)].width = min(60, max(10, width))
        xw.book["Summary"]["A1"].font = Font(bold=True)
    return buf.getvalue()


def reconcile(xlsx: bytes, frames: dict[str, pd.DataFrame]) -> list[dict]:
    """Reopen the workbook and compare row counts and key totals with the in-memory results."""
    wb = load_workbook(io.BytesIO(xlsx), read_only=False)
    res = []

    def chk(name, ok, detail):
        res.append({"check": name, "status": "PASS" if ok else "FAIL", "detail": detail})

    chk("All sheets present", wb.sheetnames == SHEETS, ", ".join(wb.sheetnames))
    for s in SHEETS:
        chk(f"{s}: header frozen", wb[s].freeze_panes == "A2", str(wb[s].freeze_panes))
        chk(f"{s}: row count", wb[s].max_row - 1 == len(frames[s]), f"{wb[s].max_row - 1} vs {len(frames[s])}")
    back = {s: pd.read_excel(io.BytesIO(xlsx), sheet_name=s) for s in ("Forecast", "Projected_Inventory", "Confirmed_Receipts", "Exceptions")}
    pairs = [("Forecast", "forecast_units"), ("Projected_Inventory", "closing_balance"), ("Projected_Inventory", "confirmed_receipts"),
             ("Confirmed_Receipts", "receipt_units"), ("Exceptions", "order_units"), ("Exceptions", "order_spend_usd")]
    for s, c in pairs:
        a = float(pd.to_numeric(back[s][c], errors="coerce").fillna(0).sum())
        b = float(pd.to_numeric(frames[s][c], errors="coerce").fillna(0).sum())
        chk(f"{s}.{c} total", abs(a - b) < 1e-6, f"{a:g} vs {b:g}")
    formula_cells = [f"{ws.title}!{c.coordinate}" for ws in wb.worksheets for row in ws.iter_rows() for c in row
                     if isinstance(c.value, str) and c.value.startswith("=")]
    chk("No formula-like text cells", not formula_cells, ", ".join(formula_cells[:5]) or "none")
    return res
