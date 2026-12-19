import io

import pandas as pd
from openpyxl import load_workbook

from dpc.exports import build_frames, reconcile, sanitize_cell, to_xlsx
from dpc.pipeline import build_plan
from dpc.scenario import MovePO, PromoChange, ScenarioError, apply_changes


def test_workbook_reconciles(sample_bundle, sample_models, sample_plan):
    frames = build_frames(sample_plan, sample_models, "sample", sample_bundle.issues_frame(), [])
    data = to_xlsx(frames)
    res = reconcile(data, frames)
    assert all(r["status"] == "PASS" for r in res), [r for r in res if r["status"] != "PASS"]
    wb = load_workbook(io.BytesIO(data))
    assert wb.sheetnames == ["Executive Summary", "Action Queue", "Inventory Projection", "Forecast", "Confirmed Receipts", "Assumptions",
                             "Data Checks"]
    cells = {r[0]: r[1] for r in wb["Executive Summary"].iter_rows(values_only=True) if r and r[0]}
    assert cells["Recommended order value (USD, not placed)"] == 4845 and cells["Items requiring action (expedite or order)"] == 4
    assert cells["Replenishment orders"] == 4 and "SYNTHETIC" in wb["Executive Summary"]["A2"].value


def test_workbook_summary_shows_change_vs_baseline(sample_bundle, sample_models, sample_plan):
    plan2 = build_plan(apply_changes(sample_bundle, [MovePO(po_line_id="PO-2011", new_plan_week=6)]), sample_models)
    frames = build_frames(plan2, sample_models, "sample", sample_bundle.issues_frame(), ["PO-2011: ETA -> week 6"], base_plan=sample_plan)
    data = to_xlsx(frames)
    assert all(r["status"] == "PASS" for r in reconcile(data, frames))
    ws = load_workbook(io.BytesIO(data))["Executive Summary"]
    rows = {r[0]: r[1:4] for r in ws.iter_rows(values_only=True) if r and r[0]}
    assert rows["Recommended order value (USD, not placed)"] == (6333, 4845, 1488)
    assert rows["Items requiring action (expedite or order)"] == (5, 4, 1)


def test_formula_like_text_sanitized(sample_bundle, sample_models, sample_plan):
    assert sanitize_cell("=HYPERLINK(\"x\")") == "'=HYPERLINK(\"x\")"
    assert sanitize_cell("+1") == "'+1" and sanitize_cell("@SUM") == "'@SUM" and sanitize_cell("ok") == "ok" and sanitize_cell(-5) == -5
    plan = sample_plan
    ex = plan.exceptions.copy()
    ex.loc[0, "product"] = "=cmd|' /C calc'!A0"
    plan2 = type(plan)(**{**plan.__dict__, "exceptions": ex})
    frames = build_frames(plan2, sample_models, "sample", sample_bundle.issues_frame(), ["=evil()"])
    data = to_xlsx(frames)
    wb = load_workbook(io.BytesIO(data))
    vals = [c.value for ws in wb.worksheets for row in ws.iter_rows() for c in row if isinstance(c.value, str)]
    assert not any(v.startswith("=") for v in vals)
    assert any(v.startswith("'=cmd") for v in vals)


def test_scenario_does_not_mutate_source(fixture_bundle):
    before = fixture_bundle.inbound.copy()
    apply_changes(fixture_bundle, [MovePO(po_line_id="PO-104", new_plan_week=4)])
    pd.testing.assert_frame_equal(before, fixture_bundle.inbound)


def test_scenario_rejects_unknown_or_unconfirmed(fixture_bundle):
    for po in ("PO-999", "PO-106"):
        try:
            apply_changes(fixture_bundle, [MovePO(po_line_id=po, new_plan_week=4)])
            raise AssertionError("should fail")
        except ScenarioError:
            pass


def test_promo_scenario_applies_lift_once_and_undo(sample_bundle, sample_models, sample_plan):
    base = sample_plan.forecast.set_index(["sku", "plan_week"])["forecast_units"]
    b = apply_changes(sample_bundle, [PromoChange(sku="HG-010", plan_week=2, lift_pct=50)])
    p = build_plan(b, sample_models)
    f = p.forecast.set_index(["sku", "plan_week"])
    from dpc.forecast import round_half_up
    assert f.loc[("HG-010", 2), "forecast_units"] == round_half_up(f.loc[("HG-010", 2), "baseline"] * 1.5)
    assert f.loc[("HG-010", 1), "forecast_units"] == base.loc[("HG-010", 1)]
    assert p.recs["HG-010"].order_units >= sample_plan.recs["HG-010"].order_units
    # existing promo replaced, not stacked
    b2 = apply_changes(sample_bundle, [PromoChange(sku="HG-004", plan_week=3, lift_pct=10)])
    p2 = build_plan(b2, sample_models).forecast.set_index(["sku", "plan_week"])
    assert p2.loc[("HG-004", 3), "lift_pct"] == 10
    # undo = drop the change -> identical to baseline
    p3 = build_plan(apply_changes(sample_bundle, []), sample_models)
    assert p3.exceptions.equals(sample_plan.exceptions)


def test_uploaded_workbook_has_accurate_provenance(sample_plan, sample_models, sample_bundle):
    from io import BytesIO

    from openpyxl import load_workbook

    frames = build_frames(sample_plan, sample_models, "Upload my CSVs", sample_bundle.issues_frame(), [], uploaded=True)
    wb = load_workbook(BytesIO(to_xlsx(frames)))
    assert wb["Executive Summary"]["A2"].value.startswith("UPLOADED DATA")
    for name in ("Executive Summary", "Assumptions"):
        assert "synthetic" not in str(list(wb[name].values)).lower()
