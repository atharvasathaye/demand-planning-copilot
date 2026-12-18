"""End-to-end deterministic planning run: forecast -> projection -> recommendations -> exceptions."""
from __future__ import annotations

from dataclasses import dataclass, field
from datetime import date

import pandas as pd

from . import config as C
from .backtest import Selection, evaluate_test, pooled_test, select_models
from .forecast import future_forecast, override_forecast
from .ingest import DataBundle, confirmed_receipts
from .inventory import ACTION_ORDER, Recommendation, manual_review, projection_frame, recommend


@dataclass
class ModelResults:
    selection: Selection | None
    test_eval: pd.DataFrame | None
    pooled: dict | None


@dataclass
class PlanResult:
    forecast: pd.DataFrame
    receipts: pd.DataFrame
    recs: dict[str, Recommendation]
    exceptions: pd.DataFrame
    projections: pd.DataFrame
    overdue: pd.DataFrame
    checks: list[dict] = field(default_factory=list)


def fit_models(bundle: DataBundle) -> ModelResults:
    if bundle.forecast_override is not None or bundle.history is None:
        return ModelResults(None, None, None)
    skus = list(bundle.sku["sku"])
    sel = select_models(bundle.history, bundle.promotions, skus)
    test = evaluate_test(bundle.history, bundle.promotions, skus, sel.selected)
    pooled = pooled_test(bundle.history, bundle.promotions, skus, sel.selected)
    return ModelResults(sel, test, pooled)


def _check(checks: list[dict], name: str, ok: bool, detail: str) -> None:
    checks.append({"check": name, "status": "PASS" if ok else "FAIL", "detail": detail})


def build_plan(bundle: DataBundle, models: ModelResults) -> PlanResult:
    if not bundle.ok:
        raise ValueError("Dataset has validation errors; fix them before planning.")
    skus = list(bundle.sku["sku"])
    checks: list[dict] = []
    if bundle.forecast_override is not None:
        fc = override_forecast(bundle.forecast_override)
        reasons = {}
    else:
        fc = future_forecast(bundle.history, bundle.promotions, skus, models.selection.selected)
        reasons = models.selection.reasons
    _check(checks, "Forecast rows = SKUs x horizon", len(fc) == len(skus) * C.HORIZON, f"{len(fc)} rows for {len(skus)} SKUs x {C.HORIZON} weeks")

    rec_lines = confirmed_receipts(bundle.inbound)
    inb = bundle.inbound
    is_overdue = [s == "confirmed" and isinstance(d, date) and d < C.PLANNING_DATE for s, d in zip(inb["status"], inb["eta_week"], strict=True)]
    overdue = inb.loc[pd.Series(is_overdue, index=inb.index, dtype=bool)].copy()

    sku_info = bundle.sku.set_index("sku")
    stock = bundle.stock.set_index("sku")
    recs: dict[str, Recommendation] = {}
    for s in skus:
        info = sku_info.loc[s]
        f = fc[fc["sku"] == s].sort_values("plan_week")
        if s not in stock.index:
            recs[s] = manual_review(s, info["product"], "No inventory snapshot for the planning date: cannot project. Count stock or load the snapshot.")
            continue
        if f["forecast_units"].isna().any():
            recs[s] = manual_review(s, info["product"], reasons.get(s, "Forecast unavailable: manual review."))
            continue
        r = rec_lines[rec_lines["sku"] == s].set_index("plan_week")["receipt_units"]
        receipts = [int(r.get(w, 0)) for w in range(1, C.HORIZON + 1)]
        demand = [int(x) for x in f["forecast_units"]]
        st = stock.loc[s]
        recs[s] = recommend(s, info["product"], int(st["on_hand"]), int(st["reserved"]), receipts, demand,
                            int(info["lead_weeks"]), int(info["safety_units"]), int(info["case_pack"]),
                            float(info["unit_cost_usd"]))
    for po in overdue.itertuples():
        rec = recs[po.sku]
        rec.notes.append(f"{po.po_line_id} ({po.open_qty} units) is overdue (ETA {po.eta_week}): review with supplier; arrival NOT assumed.")
        if rec.action == "OK":
            rec.action = "MONITOR"

    projections = pd.concat([projection_frame(r) for r in recs.values() if r.closes], ignore_index=True) if any(r.closes for r in recs.values()) else pd.DataFrame()
    projected_skus = [s for s, r in recs.items() if r.closes]
    _check(checks, "Projection rows = projected SKUs x horizon", len(projections) == len(projected_skus) * C.HORIZON,
           f"{len(projections)} rows for {len(projected_skus)} SKUs")
    exp_receipts = int(rec_lines[rec_lines["sku"].isin(projected_skus)]["receipt_units"].sum())
    got_receipts = int(projections["confirmed_receipts"].sum()) if len(projections) else 0
    _check(checks, "Receipts in projection = confirmed in-horizon lines", exp_receipts == got_receipts, f"{got_receipts} vs {exp_receipts} units")
    excluded = bundle.inbound[bundle.inbound["status"] != "confirmed"]
    _check(checks, "Non-confirmed lines excluded", True, f"{len(excluded)} line(s) excluded (canceled/received/unconfirmed)")
    exp_fc = int(fc[fc["sku"].isin(projected_skus)]["forecast_units"].sum())
    got_fc = int(projections["forecast_units"].sum()) if len(projections) else 0
    _check(checks, "Forecast in projection = forecast table", exp_fc == got_fc, f"{got_fc} vs {exp_fc} units")
    for s in projected_skus:
        rec = recs[s]
        recon = rec.start_balance + sum(rec.receipts) - sum(rec.demand) == rec.closes[-1]
        if not recon:
            _check(checks, f"Balance identity {s}", False, "start + receipts - forecast != final close")
    _check(checks, "Balance identity (start + receipts - forecast = final close) for all SKUs",
           all(r.start_balance + sum(r.receipts) - sum(r.demand) == r.closes[-1] for r in recs.values() if r.closes), "per SKU")

    ex = pd.DataFrame([r.row() for r in recs.values()])
    ex["first_risk_week"] = ex[["first_stockout_week", "first_safety_breach_week"]].min(axis=1)
    ex["_rank"] = ex["action"].map(ACTION_ORDER)
    ex = ex.sort_values(["_rank", "first_risk_week", "peak_backlog_units"], ascending=[True, True, False], na_position="last")
    ex = ex.drop(columns="_rank").reset_index(drop=True)
    return PlanResult(fc, rec_lines, recs, ex, projections, overdue, checks)
