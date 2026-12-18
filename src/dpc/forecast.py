"""Baseline forecast candidates with one documented promotion assumption.

Promotion handling (same for every candidate):
  1. Historical promoted weeks are normalized: baseline = demand_units / (1 + lift/100), using the
     known lift from promotions.csv. Non-promoted weeks: baseline = demand_units.
  2. Candidates forecast the BASELINE only.
  3. A planned lift for the target week is applied exactly once: F = baseline * (1 + lift/100).
  4. The result is rounded once, half-up, floored at zero.
Missing rows / blank demand -> NaN (invalid week), never zero-filled.
Target is synthetic UNCONSTRAINED demand_units, never units_sold.
"""
from __future__ import annotations

from datetime import date
from decimal import ROUND_HALF_UP, Decimal

import numpy as np
import pandas as pd

from . import config as C

# Simplicity rank: lower = simpler; used to break selection ties.
METHODS: dict[str, tuple[int, str]] = {
    "ma4": (1, "Mean of the last 4 valid weeks (promo-normalized baseline)"),
    "ma13": (2, "Mean of the last 13 valid weeks (promo-normalized baseline)"),
    "snaive52": (3, "Seasonal naive: baseline of the same week 52 weeks earlier"),
}
REFERENCE = "naive_last"  # reference baseline for held-out comparison only (not selectable)


def round_half_up(x: float) -> int:
    """Deterministic non-negative half-up rounding (2.5 -> 3, 0.5 -> 1, -0.4 -> 0)."""
    if x is None or not np.isfinite(x):
        raise ValueError("cannot round a missing forecast")
    q = Decimal(repr(float(x))).quantize(Decimal(1), rounding=ROUND_HALF_UP)
    return max(0, int(q))


def promo_lifts(promotions: pd.DataFrame) -> dict[tuple[str, date], float]:
    return {(r.sku, r.week): float(r.planned_lift_pct) for r in promotions.itertuples()}


def baseline_matrix(history: pd.DataFrame, promotions: pd.DataFrame, skus: list[str]) -> dict[str, np.ndarray]:
    """sku -> float array of length HISTORY_WEEKS (index 0 = history week 1). NaN = invalid week."""
    lifts = promo_lifts(promotions)
    out = {s: np.full(C.HISTORY_WEEKS, np.nan) for s in skus}
    for r in history.itertuples():
        if r.sku not in out or pd.isna(r.demand_units) or not isinstance(r.week, date):
            continue
        i = C.history_week_index(r.week)
        lift = lifts.get((r.sku, r.week), 0.0) if r.promo_flag == 1 else 0.0
        out[r.sku][i - 1] = float(r.demand_units) / (1.0 + lift / 100.0)
    return out


def actual_matrix(history: pd.DataFrame, skus: list[str]) -> dict[str, np.ndarray]:
    out = {s: np.full(C.HISTORY_WEEKS, np.nan) for s in skus}
    for r in history.itertuples():
        if r.sku in out and pd.notna(r.demand_units) and isinstance(r.week, date):
            out[r.sku][C.history_week_index(r.week) - 1] = float(r.demand_units)
    return out


def _last_valid(series: np.ndarray, origin: int, k: int) -> np.ndarray:
    """Last k valid values strictly before history week `origin` (1-based)."""
    past = series[: origin - 1]
    valid = past[~np.isnan(past)]
    return valid[-k:] if len(valid) >= k else np.array([])


def candidate_baseline(method: str, series: np.ndarray, origin: int, h: int) -> float:
    """Float baseline forecast for target week origin+h-1, using ONLY weeks < origin."""
    if method == "ma4":
        v = _last_valid(series, origin, 4)
        return float(v.mean()) if len(v) else np.nan
    if method == "ma13":
        v = _last_valid(series, origin, 13)
        return float(v.mean()) if len(v) else np.nan
    if method == "snaive52":
        src = origin + h - 1 - 52
        if src < 1 or src > origin - 1:
            return np.nan
        return float(series[src - 1])
    if method == REFERENCE:
        v = _last_valid(series, origin, 1)
        return float(v[0]) if len(v) else np.nan
    raise KeyError(method)


def finalize(baseline: float, lift_pct: float) -> float:
    """Apply planned lift once and round once. Returns NaN if the baseline is missing."""
    if not np.isfinite(baseline):
        return np.nan
    return float(round_half_up(baseline * (1.0 + lift_pct / 100.0)))


def valid_weeks(series: np.ndarray) -> int:
    return int((~np.isnan(series)).sum())


def future_forecast(history: pd.DataFrame, promotions: pd.DataFrame, skus: list[str],
                    selected: dict[str, str]) -> pd.DataFrame:
    """Forecast planning weeks 1..HORIZON from all observed history using each SKU's selected method."""
    base = baseline_matrix(history, promotions, skus)
    lifts = promo_lifts(promotions)
    origin = C.HISTORY_WEEKS + 1
    rows = []
    for s in skus:
        n_valid = valid_weeks(base[s])
        method = selected.get(s)
        for h in range(1, C.HORIZON + 1):
            wk = C.future_week_date(h)
            lift = lifts.get((s, wk), 0.0)
            if n_valid < C.MIN_VALID_WEEKS or method is None:
                rows.append(dict(sku=s, plan_week=h, week=wk, method=None, baseline=np.nan, lift_pct=lift,
                                 forecast_units=np.nan, valid_weeks=n_valid))
                continue
            b = candidate_baseline(method, base[s], origin, h)
            rows.append(dict(sku=s, plan_week=h, week=wk, method=method, baseline=b, lift_pct=lift,
                             forecast_units=finalize(b, lift), valid_weeks=n_valid))
    return pd.DataFrame(rows)


def override_forecast(forecast: pd.DataFrame) -> pd.DataFrame:
    """Fixture path: fixed forecast input, used as-is (already whole units)."""
    f = forecast.copy()
    f["plan_week"] = f["week"].map(C.future_week_index)
    f["method"] = "fixed_input"
    f["baseline"] = f["forecast_units"].astype(float)
    f["lift_pct"] = 0.0
    f["forecast_units"] = f["forecast_units"].astype(float)
    f["valid_weeks"] = np.nan
    return f[["sku", "plan_week", "week", "method", "baseline", "lift_pct", "forecast_units", "valid_weeks"]].sort_values(["sku", "plan_week"]).reset_index(drop=True)
