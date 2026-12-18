"""Forecast error metrics. All return FRACTIONS (0.20 = 20 percent). Display layers format as percent.

WAPE = sum|F-A| / sum(A)            (unavailable when sum(A) == 0)
Bias = sum(F-A) / sum(A)            (positive = over-forecast; unavailable when sum(A) == 0)
MAPE = mean(|F-A| / A) over rows with A != 0; zero-actual rows are excluded and counted.
MAE  = mean|F-A|                    (used for selection when WAPE is unavailable)
"""
from __future__ import annotations

from dataclasses import dataclass

import numpy as np


@dataclass(frozen=True)
class ErrorSummary:
    n: int
    sum_actual: float
    wape: float | None
    bias: float | None
    mape: float | None
    mape_excluded_zero_actuals: int
    mae: float | None


def _arr(x) -> np.ndarray:
    a = np.asarray(x, dtype="float64")
    if not np.all(np.isfinite(a)):
        raise ValueError("metrics require finite values; drop ineligible pairs first")
    return a


def wape(f, a) -> float | None:
    f, a = _arr(f), _arr(a)
    s = a.sum()
    return None if s == 0 else float(np.abs(f - a).sum() / s)


def bias(f, a) -> float | None:
    f, a = _arr(f), _arr(a)
    s = a.sum()
    return None if s == 0 else float((f - a).sum() / s)


def mape(f, a) -> tuple[float | None, int]:
    f, a = _arr(f), _arr(a)
    nz = a != 0
    excluded = int((~nz).sum())
    if not nz.any():
        return None, excluded
    return float(np.mean(np.abs(f[nz] - a[nz]) / a[nz])), excluded


def mae(f, a) -> float | None:
    f, a = _arr(f), _arr(a)
    return None if len(a) == 0 else float(np.mean(np.abs(f - a)))


def summarize(f, a) -> ErrorSummary:
    f, a = _arr(f), _arr(a)
    m, excl = mape(f, a)
    return ErrorSummary(n=len(a), sum_actual=float(a.sum()), wape=wape(f, a), bias=bias(f, a),
                        mape=m, mape_excluded_zero_actuals=excl, mae=mae(f, a))


def pct(x: float | None, digits: int = 1) -> str:
    return "n/a" if x is None else f"{x * 100:.{digits}f}%"


def signed_pct(x: float | None, digits: int = 1) -> str:
    return "n/a" if x is None else f"{x * 100:+.{digits}f}%"
