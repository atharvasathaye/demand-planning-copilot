"""Weekly end-of-period net balance projection and replenishment policy.

Policy (documented assumptions):
  * Start balance B0 = on_hand - reserved (reserved = already-committed customer orders; separate from forecast).
  * Week w (1..H): open_w = close_{w-1} + confirmed receipts arriving at the START of week w;
    close_w = open_w - forecast_w. Negative closes are carried forward as backorders ("projected backlog").
  * First stockout week: first close < 0. First safety breach: first close < safety_units (separately reported).
  * Review interval 1 week. An order placed now arrives at the START of week L+1 (after L full weeks).
  * Order qty = max(0, safety_units - close_{L+1}) rounded UP to case_pack. Receipts after week L+1 are
    excluded from this calculation; later weeks are monitored at future weekly reviews.
  * A stockout in weeks 1..L cannot be fixed by a regular order -> flagged EXPEDITE / TRANSFER.
  * Negative balances are never summed across weeks. "Peak backlog" = the single worst week within the
    decision window 1..L+1 (before any new order); the 8-week worst week (no new orders) is shown separately.
  * Units and spend are reported separately. Nothing is ever ordered by this tool.
"""
from __future__ import annotations

import math
from dataclasses import asdict, dataclass, field

import pandas as pd

from . import config as C

ACTION_ORDER = {"EXPEDITE": 0, "ORDER": 1, "MANUAL REVIEW": 2, "MONITOR": 3, "OK": 4}


def ceil_to_pack(units: float, pack: int) -> int:
    if pack < 1:
        raise ValueError("case_pack must be >= 1")
    if units <= 0:
        return 0
    return int(math.ceil(units / pack) * pack)


def project(start_balance: int, receipts: list[int], demand: list[int]) -> list[int]:
    if len(receipts) != len(demand):
        raise ValueError("receipts and demand must cover the same weeks")
    closes, bal = [], start_balance
    for r, d in zip(receipts, demand, strict=False):
        bal = bal + r - d
        closes.append(bal)
    return closes


@dataclass
class Recommendation:
    sku: str
    product: str
    action: str
    reason: str
    lead_weeks: int | None = None
    arrival_week: int | None = None
    safety_units: int | None = None
    case_pack: int | None = None
    unit_cost_usd: float | None = None
    start_balance: int | None = None
    first_stockout_week: int | None = None
    first_safety_breach_week: int | None = None
    peak_backlog_units: int = 0  # worst single week in weeks 1..L+1 (decision window), not a sum
    peak_backlog_horizon_units: int = 0  # worst single week in weeks 1..H assuming no new orders
    close_at_arrival: int | None = None
    raw_need_units: int | None = None
    order_units: int = 0
    order_spend_usd: float = 0.0
    expedite: bool = False
    monitor_later: bool = False
    notes: list[str] = field(default_factory=list)
    closes: list[int] = field(default_factory=list)
    closes_with_order: list[int] = field(default_factory=list)
    receipts: list[int] = field(default_factory=list)
    demand: list[int] = field(default_factory=list)

    def row(self) -> dict:
        d = asdict(self)
        d["notes"] = " | ".join(self.notes)
        for k in ("closes", "closes_with_order", "receipts", "demand"):
            d.pop(k)
        return d


def recommend(sku: str, product: str, on_hand: int, reserved: int, receipts: list[int], demand: list[int],
              lead_weeks: int, safety_units: int, case_pack: int, unit_cost_usd: float) -> Recommendation:
    H = len(demand)
    arrival = lead_weeks + C.REVIEW_INTERVAL_WEEKS  # week L+1
    if arrival > H:
        raise ValueError(f"arrival week {arrival} beyond horizon {H}")
    b0 = on_hand - reserved
    closes = project(b0, receipts, demand)
    first_so = next((w for w, c in enumerate(closes, 1) if c < 0), None)
    first_sb = next((w for w, c in enumerate(closes, 1) if c < safety_units), None)
    close_arr = closes[arrival - 1]
    raw_need = max(0, safety_units - close_arr)
    order = ceil_to_pack(raw_need, case_pack)
    with_order = [c + (order if w >= arrival else 0) for w, c in enumerate(closes, 1)]
    expedite = first_so is not None and first_so < arrival
    later = [w for w, c in enumerate(with_order, 1) if w > arrival and c < safety_units]
    peak = max(0, -min(closes[:arrival]))
    peak_h = max(0, -min(closes))
    notes = []
    if expedite:
        notes.append(f"Projected stockout in week {first_so}, before a regular order can arrive (week {arrival}): consider expedite or transfer. A regular order cannot fix it.")
    elif first_sb is not None and first_sb < arrival:
        notes.append(f"Safety stock breached in week {first_sb}, before a regular order can arrive (week {arrival}).")
    if later:
        span = f"week {later[0]}" if len(later) == 1 else f"weeks {later[0]}-{later[-1]}" if later == list(range(later[0], later[-1] + 1)) else "weeks " + ", ".join(map(str, later))
        lead_in = "With the proposed order, stock is still below safety" if order > 0 else "Stock falls below safety"
        notes.append(f"{lead_in} in {span}, after week {arrival}; next week's review handles that.")
    if expedite:
        action = "EXPEDITE"
    elif order > 0:
        action = "ORDER"
    elif first_sb is not None or later:
        action = "MONITOR"
    else:
        action = "OK"
    reason = (f"Week {arrival} projected close {close_arr} vs safety {safety_units}: need {raw_need}, "
              f"rounded up to case pack {case_pack} = {order} units.")
    return Recommendation(
        sku=sku, product=product, action=action, reason=reason, lead_weeks=lead_weeks, arrival_week=arrival,
        safety_units=safety_units, case_pack=case_pack, unit_cost_usd=unit_cost_usd, start_balance=b0,
        first_stockout_week=first_so, first_safety_breach_week=first_sb, peak_backlog_units=peak, peak_backlog_horizon_units=peak_h,
        close_at_arrival=close_arr, raw_need_units=raw_need, order_units=order,
        order_spend_usd=round(order * unit_cost_usd, 2), expedite=expedite, monitor_later=bool(later),
        notes=notes, closes=closes, closes_with_order=with_order, receipts=list(receipts), demand=list(demand),
    )


def manual_review(sku: str, product: str, reason: str) -> Recommendation:
    return Recommendation(sku=sku, product=product, action="MANUAL REVIEW", reason=reason,
                          notes=["Automatic order suppressed."])


def projection_frame(rec: Recommendation) -> pd.DataFrame:
    if not rec.closes:
        return pd.DataFrame()
    rows = []
    bal = rec.start_balance
    for w in range(1, len(rec.closes) + 1):
        rows.append(dict(
            sku=rec.sku, plan_week=w, week=C.future_week_date(w), opening_balance=bal,
            confirmed_receipts=rec.receipts[w - 1], forecast_units=rec.demand[w - 1],
            closing_balance=rec.closes[w - 1],
            projected_backlog=max(0, -rec.closes[w - 1]),
            below_safety=rec.closes[w - 1] < rec.safety_units,
            proposed_order_receipt=rec.order_units if w == rec.arrival_week else 0,
            closing_with_order=rec.closes_with_order[w - 1],
        ))
        bal = rec.closes[w - 1]
    return pd.DataFrame(rows)
