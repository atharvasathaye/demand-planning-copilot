"""Deterministic synthetic data generator (seed 42). All products and POs are fictional.

Run: python -m dpc.generate [--out data/sample]
"""
from __future__ import annotations

import argparse
import math
from pathlib import Path

import numpy as np
import pandas as pd

from . import config as C

# sku, product, category, lead_weeks, safety_units, case_pack, unit_cost_usd, profile, base, amp, peak_woy, cover_weeks
SKUS = [
    ("HG-001", "Patio storage box 120 gal", "Garden storage", 3, 40, 4, 62.00, "seasonal", 55, 0.85, 22, 4.6),
    ("HG-002", "Raised garden bed kit", "Garden", 4, 30, 6, 48.50, "seasonal", 40, 0.90, 15, 7.5),
    ("HG-003", "Stackable storage bin 30 L", "Home storage", 2, 120, 24, 6.75, "steady", 210, 0.0, 0, 1.4),
    ("HG-004", "Under-bed storage tote", "Home storage", 2, 60, 12, 9.20, "promoted", 130, 0.05, 50, 2.4),
    ("HG-005", "Outdoor bench 2-seat", "Garden furniture", 5, 15, 2, 88.00, "seasonal", 22, 0.80, 24, 10.0),
    ("HG-006", "Garage tool cabinet", "Garage", 3, 25, 2, 74.00, "steady", 34, 0.0, 0, 5.5),
    ("HG-007", "Replacement bin lid", "Home storage", 2, 4, 6, 2.10, "intermittent", 3, 0.0, 0, 6.0),
    ("HG-008", "Wall shelf kit", "Home organization", 2, 45, 8, 21.00, "promoted", 85, 0.0, 0, 3.6),
    ("HG-009", "Planter 18 in", "Garden", 3, 35, 12, 11.40, "seasonal", 70, 0.95, 18, 7.0),
    ("HG-010", "Laundry hamper", "Home organization", 2, 50, 6, 14.80, "steady", 95, 0.10, 48, 3.4),
    ("HG-011", "Compact deck box", "Garden storage", 3, 20, 4, 39.00, "new", 30, 0.0, 0, 2.0),
    ("HG-012", "Shed shelf bracket set", "Garage", 2, 6, 10, 3.60, "intermittent", 4, 0.0, 0, 3.0),
]

# Past promotions: (sku, history week index, lift pct). Future promotions: (sku, planning week, lift pct).
PAST_PROMOS = [
    ("HG-004", 12, 20), ("HG-004", 30, 25), ("HG-004", 47, 20), ("HG-004", 66, 30),
    ("HG-004", 79, 25), ("HG-004", 95, 20),
    ("HG-008", 20, 30), ("HG-008", 44, 20), ("HG-008", 71, 30), ("HG-008", 90, 25),
    ("HG-010", 50, 15), ("HG-010", 83, 20),
]
FUTURE_PROMOS = [("HG-004", 3, 25), ("HG-008", 5, 30)]

# Supply-constrained weeks (sales < demand) per SKU: history week indexes.
STOCKOUT_WEEKS = {"HG-003": [58, 59, 97], "HG-006": [33], "HG-009": [70, 71], "HG-001": [76]}
MISSING_ROW = ("HG-010", 40)  # whole row absent -> reported as a gap, never filled
NULL_DEMAND = ("HG-006", 70)  # demand_units unknown (blank), not zero
NEW_SKU_WEEKS = 3  # HG-011 launched 3 weeks before the planning date
NO_SNAPSHOT_SKU = "HG-012"  # missing inventory snapshot -> manual review


def _woy(d) -> int:
    return d.isocalendar()[1]


def _expected_level(spec, d, i: int) -> float:
    """Noise-free demand level used ONLY to size the synthetic opening stock (data design, not inference)."""
    _s, _p, _c, _l, _ss, _cp, _uc, profile, base, amp, peak, _cover = spec
    if profile == "intermittent":
        return base * 0.35
    season = 1.0 + amp * math.cos(2 * math.pi * (_woy(d) - peak) / 52.0) if amp else 1.0
    return base * max(season, 0.05) * (1.0 + 0.0015 * (i - 52))


def generate(out_dir: Path, seed: int = C.SEED) -> dict[str, pd.DataFrame]:
    rng = np.random.default_rng(seed)
    out_dir = Path(out_dir)
    out_dir.mkdir(parents=True, exist_ok=True)

    sku_df = pd.DataFrame(
        [s[:7] for s in SKUS],
        columns=["sku", "product", "category", "lead_weeks", "safety_units", "case_pack", "unit_cost_usd"],
    )
    past_lift = {(s, w): lift for s, w, lift in PAST_PROMOS}

    hist_rows = []
    for sku, _p, _c, _l, _s, _cp, _uc, profile, base, amp, peak, _cover in SKUS:
        for i in range(1, C.HISTORY_WEEKS + 1):
            d = C.history_week_date(i)
            if profile == "new" and i <= C.HISTORY_WEEKS - NEW_SKU_WEEKS:
                continue
            if profile == "intermittent":
                level = float(rng.integers(1, 2 * base + 1)) if rng.random() < 0.35 else 0.0
            else:
                season = 1.0 + amp * math.cos(2 * math.pi * (_woy(d) - peak) / 52.0) if amp else 1.0
                trend = 1.0 + 0.0015 * (i - 52)
                level = base * max(season, 0.05) * trend * rng.normal(1.0, 0.12)
            lift = past_lift.get((sku, i), 0)
            demand = max(0, int(round(level * (1 + lift / 100))))
            sold, stockout = demand, 0
            if i in STOCKOUT_WEEKS.get(sku, []) and demand > 0:
                sold = int(math.floor(demand * rng.uniform(0.5, 0.85)))
                stockout = 1
            if (sku, i) == MISSING_ROW:
                continue
            demand_field: object = demand
            if (sku, i) == NULL_DEMAND:
                demand_field = None
            hist_rows.append(
                {"sku": sku, "week": d.isoformat(), "demand_units": demand_field, "units_sold": sold,
                 "promo_flag": 1 if lift else 0, "stockout_flag": stockout}
            )
    hist_df = pd.DataFrame(hist_rows)
    hist_df["demand_units"] = hist_df["demand_units"].astype("Int64")

    stock_rows = []
    for spec in SKUS:
        sku, cover = spec[0], spec[-1]
        if sku == NO_SNAPSHOT_SKU:
            continue
        whole, frac = int(cover), cover - int(cover)
        levels = [_expected_level(spec, C.future_week_date(h), C.HISTORY_WEEKS + h) for h in range(1, whole + 2)]
        on_hand = int(round(sum(levels[:whole]) + frac * levels[whole])) + int(rng.integers(0, 6))
        reserved = int(min(on_hand, round(on_hand * rng.uniform(0.02, 0.10))))
        stock_rows.append({"as_of": C.PLANNING_DATE.isoformat(), "sku": sku, "on_hand": on_hand, "reserved": reserved})
    stock_df = pd.DataFrame(stock_rows)

    fw = C.future_week_date
    inbound_df = pd.DataFrame(
        [
            ("PO-2001", "HG-003", fw(4), 240, "confirmed"),
            ("PO-2002", "HG-004", fw(2), 120, "confirmed"),
            ("PO-2003", "HG-004", fw(2), 60, "confirmed"),  # second line, same SKU/week -> aggregated
            ("PO-2004", "HG-008", fw(3), 96, "confirmed"),
            ("PO-2005", "HG-008", fw(3), 96, "canceled"),
            ("PO-2006", "HG-006", fw(1), 20, "received"),
            ("PO-2007", "HG-010", fw(2), 120, "unconfirmed"),
            ("PO-2008", "HG-005", fw(-1), 10, "confirmed"),  # ETA 2026-11-30, overdue -> review, not assumed
            ("PO-2009", "HG-002", fw(10), 120, "confirmed"),  # beyond 8-week horizon
            ("PO-2010", "HG-009", fw(5), 144, "confirmed"),
            ("PO-2011", "HG-001", fw(2), 40, "confirmed"),
        ],
        columns=["po_line_id", "sku", "eta_week", "open_qty", "status"],
    )
    inbound_df["eta_week"] = inbound_df["eta_week"].map(lambda d: d.isoformat())

    promo_rows = [{"sku": s, "week": C.history_week_date(w).isoformat(), "planned_lift_pct": lift} for s, w, lift in PAST_PROMOS]
    promo_rows += [{"sku": s, "week": fw(w).isoformat(), "planned_lift_pct": lift} for s, w, lift in FUTURE_PROMOS]
    promo_df = pd.DataFrame(promo_rows)

    frames = {"sku": sku_df, "history": hist_df, "stock": stock_df, "inbound": inbound_df, "promotions": promo_df}
    for name, df in frames.items():
        df.to_csv(out_dir / f"{name}.csv", index=False, lineterminator="\n")
    return frames


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--out", default=str(C.SAMPLE_DIR))
    ap.add_argument("--seed", type=int, default=C.SEED)
    a = ap.parse_args()
    frames = generate(Path(a.out), a.seed)
    for k, v in frames.items():
        print(f"{k}.csv: {len(v)} rows")


if __name__ == "__main__":
    main()
