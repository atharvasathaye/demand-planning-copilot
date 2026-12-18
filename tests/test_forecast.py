from datetime import date

import numpy as np
import pandas as pd
import pytest

from dpc import config as C
from dpc.backtest import backtest_pairs, origins, select_models
from dpc.forecast import baseline_matrix, candidate_baseline, finalize, future_forecast


def _hist(sku, values, promo_weeks=()):
    rows = []
    for i, v in enumerate(values, 1):
        if v is None:
            continue
        rows.append(dict(sku=sku, week=C.history_week_date(i), demand_units=v, units_sold=v,
                         promo_flag=1 if i in promo_weeks else 0, stockout_flag=0))
    df = pd.DataFrame(rows)
    df["demand_units"] = df["demand_units"].astype("Int64")
    return df


def _promos(rows):
    return pd.DataFrame(rows, columns=["sku", "week", "planned_lift_pct"])


def test_split_origins_use_whole_horizons_only():
    assert origins("validation") == list(range(65, 82))  # 65..81, horizons end <= 88
    assert origins("test") == list(range(89, 98))  # 89..97, horizons end <= 104
    assert max(origins("validation")) + C.HORIZON - 1 == 88


def test_no_leakage_future_data_cannot_change_earlier_forecasts(sample_bundle):
    h = sample_bundle.history.copy()
    o = 80
    before = backtest_pairs(h, sample_bundle.promotions, ["HG-003", "HG-001"], "validation")
    before = before[before["origin"] <= o]
    h2 = h.copy()
    mask = h2["week"].map(lambda d: C.history_week_index(d) >= o)
    h2.loc[mask, "demand_units"] = (h2.loc[mask, "demand_units"] * 5 + 999).astype("Int64")
    after = backtest_pairs(h2, sample_bundle.promotions, ["HG-003", "HG-001"], "validation")
    after = after[after["origin"] <= o]
    for m in ["ma4", "ma13", "snaive52", "naive_last"]:
        pd.testing.assert_series_equal(before[m].reset_index(drop=True), after[m].reset_index(drop=True))
    # and actuals for targets >= o did change, proving the perturbation was real
    assert not before["actual"].equals(after["actual"])


def test_final_forecast_uses_only_observed_history(sample_bundle, sample_models):
    f1 = future_forecast(sample_bundle.history, sample_bundle.promotions, ["HG-003"], sample_models.selection.selected)
    h2 = sample_bundle.history[sample_bundle.history["week"] < C.history_week_date(60)]
    base = baseline_matrix(h2, sample_bundle.promotions, ["HG-003"])
    assert np.isnan(base["HG-003"][60:]).all()
    assert len(f1) == C.HORIZON


def test_promo_normalized_and_lift_applied_once():
    vals = [100] * 104
    vals[99] = 120  # week 100 promoted +20%
    h = _hist("A", vals, promo_weeks={100})
    p = _promos([("A", C.history_week_date(100), 20.0), ("A", C.future_week_date(2), 20.0)])
    base = baseline_matrix(h, p, ["A"])["A"]
    assert base[99] == pytest.approx(100.0)  # normalized, not 120
    f = future_forecast(h, p, ["A"], {"A": "ma4"})
    assert list(f["forecast_units"]) == [100, 120, 100, 100, 100, 100, 100, 100]  # 100 * 1.2 once, not 144


def test_missing_weeks_are_not_filled():
    vals = [10] * 104
    vals[50] = None
    h = _hist("A", vals)
    base = baseline_matrix(h, _promos([]), ["A"])["A"]
    assert np.isnan(base[50]) and np.nansum(base) == 1030
    # seasonal naive targeting a missing source week is unavailable, not zero
    assert candidate_baseline("snaive52", base, 100, 3) == 10.0  # target 102 -> source week 50 is present
    assert np.isnan(candidate_baseline("snaive52", base, 100, 4))  # target 103 -> source week 51 is missing


def test_tie_breaks_to_simplest_method():
    h = _hist("A", [50] * 104)
    sel = select_models(h, _promos([]), ["A"])
    assert sel.selected["A"] == "ma4"
    assert "Tie" in sel.reasons["A"]


def test_fewer_than_four_valid_weeks_is_manual_review():
    h = _hist("N", [None] * 101 + [5, 6, 7])
    sel = select_models(h, _promos([]), ["N"])
    assert "N" not in sel.selected and "manual review" in sel.reasons["N"]
    f = future_forecast(h, _promos([]), ["N"], sel.selected)
    assert f["forecast_units"].isna().all()


def test_zero_actual_sku_uses_mae():
    h = _hist("Z", [0] * 104)
    sel = select_models(h, _promos([]), ["Z"])
    row = sel.table[sel.table["sku"] == "Z"].iloc[0]
    assert row["wape"] is None and row["metric_used"] == "MAE"
    assert sel.selected["Z"] == "ma4"


def test_changed_sku_filter_does_not_change_results(sample_bundle):
    all_sel = select_models(sample_bundle.history, sample_bundle.promotions, list(sample_bundle.sku["sku"]))
    one = select_models(sample_bundle.history, sample_bundle.promotions, ["HG-004"])
    assert one.selected["HG-004"] == all_sel.selected["HG-004"]
    a = all_sel.table[all_sel.table["sku"] == "HG-004"].reset_index(drop=True)
    pd.testing.assert_frame_equal(a, one.table.reset_index(drop=True))


def test_common_pairs_and_coverage_reported(sample_models):
    t = sample_models.selection.table
    assert set(t["method"]) == {"ma4", "ma13", "snaive52"}
    hg6 = t[t["sku"] == "HG-006"]
    assert (hg6["pairs"] < hg6["total_pairs"]).all()  # blank demand week removed from common pairs
    assert hg6["pairs"].nunique() == 1  # all candidates compared on the same pairs


def test_held_out_reported_against_naive_honestly(sample_models):
    te = sample_models.test_eval
    assert {"sel_wape", "naive_wape", "beats_naive"} <= set(te.columns)
    assert (te["beats_naive"] == False).sum() >= 1  # noqa: E712  - honest reporting keeps losses visible
    assert sample_models.pooled["pairs"] > 0


def test_finalize_missing_baseline_is_nan():
    assert np.isnan(finalize(float("nan"), 20))
    assert finalize(162.5, 0) == 163


def test_date_helpers_roundtrip():
    for i in (1, 52, 104):
        assert C.history_week_index(C.history_week_date(i)) == i
    assert C.future_week_date(1) == date(2026, 12, 14) and C.future_week_index(date(2027, 1, 4)) == 4
