"""Shared, cached objects must never be mutated by a session (Streamlit shares cache_resource across users)."""
import hashlib
from concurrent.futures import ThreadPoolExecutor

import pandas as pd

from dpc.pipeline import build_plan
from dpc.scenario import POChange, PromoChange, apply_changes


def _digest(b) -> str:
    h = hashlib.sha256()
    for df in (b.sku, b.stock, b.inbound, b.promotions, b.history):
        h.update(pd.util.hash_pandas_object(df.astype(str), index=True).values.tobytes())
    return h.hexdigest()


SCENARIOS = [[], [POChange(po_line_id="PO-2011", new_plan_week=6)], [POChange(po_line_id="PO-2002", new_open_qty=60)],
             [PromoChange(sku="HG-010", plan_week=2, lift_pct=40)],
             [POChange(po_line_id="PO-2011", new_plan_week=6), PromoChange(sku="HG-004", plan_week=3, lift_pct=0)]]


def test_parallel_sessions_get_independent_correct_results(sample_bundle, sample_models):
    before = _digest(sample_bundle)
    serial = [build_plan(apply_changes(sample_bundle, sc), sample_models).exceptions for sc in SCENARIOS]
    with ThreadPoolExecutor(max_workers=8) as pool:
        futures = [pool.submit(lambda i=i: (i, build_plan(apply_changes(sample_bundle, SCENARIOS[i]), sample_models).exceptions))
                   for _ in range(6) for i in range(len(SCENARIOS))]
        for f in futures:
            i, ex = f.result()
            pd.testing.assert_frame_equal(ex, serial[i])
    assert _digest(sample_bundle) == before  # shared bundle untouched
    assert serial[1].set_index("sku").loc["HG-001", "order_units"] == 24 and serial[0].set_index("sku").loc["HG-001", "order_units"] == 0


def test_model_results_not_mutated_by_planning(sample_bundle, sample_models):
    sel = dict(sample_models.selection.selected)
    te = sample_models.test_eval.copy()
    for sc in SCENARIOS:
        build_plan(apply_changes(sample_bundle, sc), sample_models)
    assert sel == sample_models.selection.selected
    pd.testing.assert_frame_equal(te, sample_models.test_eval)
