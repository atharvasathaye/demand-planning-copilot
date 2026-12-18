"""Expanding-origin backtest and per-SKU model selection.

Splits on history week index (1..104):
  weeks 1-64   initial history only
  weeks 65-88  selection (validation) - origins whose whole 8-week horizon lies in 65..88 (origins 65..81)
  weeks 89-104 final evaluation (untouched by selection) - origins 89..97
At origin o the model sees weeks < o only and forecasts o..o+7 (full 8-week horizon).
Candidates are compared on COMMON eligible pairs (actual known and every candidate available).
"""
from __future__ import annotations

from dataclasses import dataclass

import numpy as np
import pandas as pd

from . import config as C
from . import metrics as M
from .forecast import METHODS, REFERENCE, actual_matrix, baseline_matrix, candidate_baseline, finalize, promo_lifts, valid_weeks


def origins(split: str) -> list[int]:
    if split == "validation":
        lo, hi = C.INITIAL_HISTORY_WEEKS + 1, C.VALIDATION_END
    elif split == "test":
        lo, hi = C.VALIDATION_END + 1, C.TEST_END
    else:
        raise KeyError(split)
    return [o for o in range(lo, hi + 1) if o + C.HORIZON - 1 <= hi]


def backtest_pairs(history: pd.DataFrame, promotions: pd.DataFrame, skus: list[str],
                   split: str, methods: list[str] | None = None) -> pd.DataFrame:
    methods = methods or list(METHODS) + [REFERENCE]
    base = baseline_matrix(history, promotions, skus)
    act = actual_matrix(history, skus)
    lifts = promo_lifts(promotions)
    rows = []
    for s in skus:
        for o in origins(split):
            for h in range(1, C.HORIZON + 1):
                t = o + h - 1
                wk = C.history_week_date(t)
                lift = lifts.get((s, wk), 0.0)
                a = act[s][t - 1]
                rec = dict(sku=s, split=split, origin=o, h=h, target_week=t, actual=a)
                for m in methods:
                    rec[m] = finalize(candidate_baseline(m, base[s], o, h), lift)
                rows.append(rec)
    return pd.DataFrame(rows)


def common_pairs(df: pd.DataFrame, methods: list[str]) -> pd.DataFrame:
    mask = df["actual"].notna()
    for m in methods:
        mask &= df[m].notna()
    return df[mask]


@dataclass
class Selection:
    table: pd.DataFrame  # per SKU x method metrics on validation
    selected: dict[str, str]
    reasons: dict[str, str]


def select_models(history: pd.DataFrame, promotions: pd.DataFrame, skus: list[str]) -> Selection:
    pairs = backtest_pairs(history, promotions, skus, "validation", list(METHODS))
    base = baseline_matrix(history, promotions, skus)
    final_origin = C.HISTORY_WEEKS + 1
    rows, selected, reasons = [], {}, {}
    for s in skus:
        if valid_weeks(base[s]) < C.MIN_VALID_WEEKS:
            reasons[s] = f"Only {valid_weeks(base[s])} valid historical week(s) (< {C.MIN_VALID_WEEKS}): manual review, automatic order suppressed."
            continue
        # A method is only selectable if it can also produce the live forecast.
        live = [m for m in METHODS if np.isfinite(candidate_baseline(m, base[s], final_origin, 1))]
        g = pairs[pairs["sku"] == s]
        cp = common_pairs(g, list(METHODS))
        total = len(g)
        scores = {}
        for m in METHODS:
            if len(cp) == 0:
                e = None
            else:
                e = M.summarize(cp[m], cp["actual"])
            rows.append(dict(sku=s, method=m, pairs=len(cp), total_pairs=total,
                             coverage=(len(cp) / total) if total else 0.0,
                             wape=e.wape if e else None, mae=e.mae if e else None, bias=e.bias if e else None,
                             metric_used=("WAPE" if e and e.wape is not None else "MAE") if e else None))
            if e is not None and m in live:
                scores[m] = e.wape if e.wape is not None else e.mae
        if not scores:
            fallback = min(live, key=lambda m: METHODS[m][0]) if live else None
            if fallback:
                selected[s] = fallback
                reasons[s] = f"No common validation pairs; fell back to simplest available method {fallback}."
            else:
                reasons[s] = "No method can forecast this SKU: manual review."
            continue
        best = min(scores.items(), key=lambda kv: (round(kv[1], 12), METHODS[kv[0]][0]))
        selected[s] = best[0]
        used = rows[-1]["metric_used"]
        tied = [m for m, v in scores.items() if round(v, 12) == round(best[1], 12)]
        tie_note = f" Tie between {tied}; simplest chosen." if len(tied) > 1 else ""
        reasons[s] = f"Lowest validation {used} ({best[1]:.3f}) on {len(cp)} common pairs (horizons 1-{C.HORIZON}).{tie_note}"
    return Selection(pd.DataFrame(rows), selected, reasons)


def evaluate_test(history: pd.DataFrame, promotions: pd.DataFrame, skus: list[str], selected: dict[str, str]) -> pd.DataFrame:
    """Held-out (weeks 89-104) results: selected method vs naive_last reference, on common pairs."""
    methods = list(METHODS) + [REFERENCE]
    pairs = backtest_pairs(history, promotions, skus, "test", methods)
    out = []
    for s in skus:
        if s not in selected:
            continue
        g = pairs[pairs["sku"] == s]
        cp = common_pairs(g, [selected[s], REFERENCE])
        sel = M.summarize(cp[selected[s]], cp["actual"]) if len(cp) else None
        ref = M.summarize(cp[REFERENCE], cp["actual"]) if len(cp) else None
        out.append(dict(
            sku=s, selected_method=selected[s], pairs=len(cp), total_pairs=len(g),
            coverage=len(cp) / len(g) if len(g) else 0.0,
            sel_wape=sel.wape if sel else None, sel_bias=sel.bias if sel else None,
            sel_mape=sel.mape if sel else None, mape_zero_excluded=sel.mape_excluded_zero_actuals if sel else None,
            sel_mae=sel.mae if sel else None,
            naive_wape=ref.wape if ref else None, naive_mae=ref.mae if ref else None,
            beats_naive=(None if not sel else (sel.wape < ref.wape if sel.wape is not None and ref.wape is not None
                                                  else sel.mae < ref.mae)),
        ))
    return pd.DataFrame(out)


def pooled_test(history: pd.DataFrame, promotions: pd.DataFrame, skus: list[str], selected: dict[str, str]) -> dict:
    methods = list(METHODS) + [REFERENCE]
    pairs = backtest_pairs(history, promotions, [s for s in skus if s in selected], "test", methods)
    pairs["selected"] = [r[selected[r["sku"]]] for _, r in pairs.iterrows()]
    cp = pairs[pairs["actual"].notna() & pairs["selected"].notna() & pairs[REFERENCE].notna()]
    sel = M.summarize(cp["selected"], cp["actual"])
    ref = M.summarize(cp[REFERENCE], cp["actual"])
    return {"pairs": len(cp), "total_pairs": len(pairs), "selected": sel, "naive_last": ref}
