import random

import pytest

from dpc import config as C
from dpc.ingest import load_dir
from dpc.inventory import ceil_to_pack, project, recommend
from dpc.pipeline import build_plan, fit_models
from dpc.scenario import MovePO, apply_changes

H = C.HORIZON


def fx(receipts, demand=None, **kw):
    demand = demand or [40] * H
    args = dict(sku="X", product="x", on_hand=100, reserved=10, receipts=receipts, demand=demand, lead_weeks=2,
                safety_units=20, case_pack=12, unit_cost_usd=50.0)
    args.update(kw)
    return recommend(**args)


def test_hand_check_baseline():
    r = fx([0, 36, 0, 0, 0, 0, 0, 0])
    assert r.closes[:3] == [50, 46, 6]
    assert r.arrival_week == 3 and r.close_at_arrival == 6 and r.raw_need_units == 14
    assert r.order_units == 24 and r.order_spend_usd == 1200.0
    assert not r.expedite


def test_hand_check_delayed_receipt():
    r = fx([0, 0, 0, 36, 0, 0, 0, 0])
    assert r.closes[:3] == [50, 10, -30]
    assert r.order_units == 60 and r.raw_need_units == 50
    assert r.first_stockout_week == 3 and not r.expedite  # stockout at L+1 is fixable by the regular order
    assert r.first_safety_breach_week == 2


def test_hand_check_early_shortage_needs_expedite():
    r = fx([0] * H, demand=[60, 60, 40, 40, 40, 40, 40, 40])
    assert r.closes[:3] == [30, -30, -70]
    assert r.first_stockout_week == 2 < r.arrival_week == 3
    assert r.expedite and r.action == "EXPEDITE"
    assert r.peak_backlog_units == 70  # worst single week in weeks 1..3, never a sum (30 + 70)


def test_hand_check_through_csv_pipeline():
    b = load_dir(C.FIXTURE_DIR)
    m = fit_models(b)
    base = build_plan(b, m).recs
    assert base["FX-01"].closes[:3] == [50, 46, 6] and base["FX-01"].order_units == 24
    assert base["FX-02"].closes[:3] == [30, -30, -70] and base["FX-02"].action == "EXPEDITE"
    scen = build_plan(apply_changes(b, [MovePO(po_line_id="PO-104", new_plan_week=4)]), m).recs
    assert scen["FX-01"].closes[:3] == [50, 10, -30] and scen["FX-01"].order_units == 60
    assert scen["FX-02"].order_units == base["FX-02"].order_units  # no cross-SKU contamination
    assert b.inbound.set_index("po_line_id").loc["PO-104", "eta_week"] == C.future_week_date(2)  # source unchanged


@pytest.mark.parametrize("lead", range(1, 7))
def test_lead_time_boundaries(lead):
    d = [10] * H
    # Stockout exactly at week L -> expedite; exactly at week L+1 -> regular order fixes it.
    on_hand_at_L = 10 * lead - 1
    r = fx([0] * H, demand=d, on_hand=on_hand_at_L, reserved=0, lead_weeks=lead, safety_units=0, case_pack=1)
    assert r.first_stockout_week == lead and r.expedite
    r2 = fx([0] * H, demand=d, on_hand=10 * lead, reserved=0, lead_weeks=lead, safety_units=0, case_pack=1)
    assert r2.first_stockout_week == lead + 1 and not r2.expedite and r2.order_units == 10


def test_receipts_after_arrival_week_excluded_from_order():
    a = fx([0, 36, 0, 0, 0, 0, 0, 0])
    b = fx([0, 36, 0, 500, 500, 0, 0, 0])
    assert a.order_units == b.order_units == 24


def test_zero_demand_and_pack_rounding():
    r = fx([0] * H, demand=[0] * H, on_hand=5, reserved=0)
    assert r.closes == [5] * H and r.raw_need_units == 15 and r.order_units == 24
    assert ceil_to_pack(0, 12) == 0 and ceil_to_pack(1, 12) == 12 and ceil_to_pack(12, 12) == 12 and ceil_to_pack(13, 12) == 24
    with pytest.raises(ValueError):
        ceil_to_pack(5, 0)


def test_reserved_is_subtracted_once_and_separately_from_forecast():
    r = fx([0] * H, demand=[0] * H, on_hand=100, reserved=30)
    assert r.start_balance == 70 and r.closes[0] == 70


def test_invariant_earlier_receipt_never_worsens_projection():
    rng = random.Random(7)
    for _ in range(500):
        demand = [rng.randint(0, 80) for _ in range(H)]
        qty, late = rng.randint(1, 100), rng.randint(2, H)
        early = rng.randint(1, late - 1)
        r_late = [0] * H
        r_late[late - 1] = qty
        r_early = [0] * H
        r_early[early - 1] = qty
        bal = rng.randint(0, 200)
        cl, ce = project(bal, r_late, demand), project(bal, r_early, demand)
        assert all(e >= lt for e, lt in zip(ce, cl, strict=True))
        kw = dict(on_hand=bal, reserved=0, demand=demand)
        assert fx(r_early, **kw).order_units <= fx(r_late, **kw).order_units


def test_invariant_higher_demand_never_reduces_order():
    rng = random.Random(11)
    for _ in range(500):
        d = [rng.randint(0, 60) for _ in range(H)]
        d2 = [x + rng.randint(0, 20) for x in d]
        rec = [rng.choice([0, 0, 0, 24, 48]) for _ in range(H)]
        kw = dict(on_hand=rng.randint(0, 300), reserved=0, lead_weeks=rng.randint(1, 6), case_pack=rng.choice([1, 4, 12]),
                  safety_units=rng.randint(0, 50))
        assert fx(rec, demand=d2, **kw).order_units >= fx(rec, demand=d, **kw).order_units


def test_no_cross_sku_contamination_in_sample(sample_bundle, sample_models):
    base = build_plan(sample_bundle, sample_models).recs
    scen = build_plan(apply_changes(sample_bundle, [MovePO(po_line_id="PO-2011", new_plan_week=6)]), sample_models).recs
    for s in base:
        if s != "HG-001":
            assert base[s].closes == scen[s].closes and base[s].order_units == scen[s].order_units
    assert (base["HG-001"].order_units, scen["HG-001"].order_units) == (0, 24)


def test_manual_review_cases_get_no_order(sample_plan):
    r11, r12 = sample_plan.recs["HG-011"], sample_plan.recs["HG-012"]
    assert r11.action == r12.action == "MANUAL REVIEW"
    assert r11.order_units == r12.order_units == 0
    assert "3 valid historical week" in r11.reason
    assert "No inventory snapshot" in r12.reason


def test_join_checks_pass(sample_plan):
    assert all(c["status"] == "PASS" for c in sample_plan.checks), sample_plan.checks
