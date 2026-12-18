"""Plain-English, deterministic explanations of each recommendation (no AI involved)."""
from __future__ import annotations

from . import config as C
from .inventory import Recommendation


def _wk(w: int) -> str:
    return f"week {w} ({C.future_week_date(w):%b %d})"


def why(rec: Recommendation) -> str:
    if rec.action == "MANUAL REVIEW":
        return f"{rec.product}: {rec.reason} A planner needs to set this order by hand."
    arr = rec.arrival_week
    cases = rec.order_units // rec.case_pack if rec.case_pack else 0
    order_txt = (f"Order **{rec.order_units:,} units** ({cases} cases of {rec.case_pack}, about ${rec.order_spend_usd:,.0f}) today "
                 f"so stock is back to the safety level of {rec.safety_units:,} when it lands in {_wk(arr)}.")
    if rec.action == "EXPEDITE":
        return (f"**{rec.product} runs out in {_wk(rec.first_stockout_week)}**, before a regular order can arrive in {_wk(arr)}. "
                f"Expedite or transfer stock to cover up to **{rec.peak_backlog_units:,} units** of projected backorders. Then: " + order_txt)
    if rec.action == "ORDER":
        lead = (f"Stock drops below safety in {_wk(rec.first_safety_breach_week)}"
                if rec.first_safety_breach_week else "Stock falls short of safety")
        return (f"{lead} and would close {_wk(arr)} at {rec.close_at_arrival:,} units against a safety level of "
                f"{rec.safety_units:,}. " + order_txt)
    if rec.action == "MONITOR":
        risk = (f"Projected to drop below safety in {_wk(rec.first_safety_breach_week)}"
                if rec.first_safety_breach_week else "No shortage projected")
        extra = " A supplier line needs follow-up (see notes)." if any("overdue" in n for n in rec.notes) else ""
        return (f"{risk}, which is after a new order would arrive in {_wk(arr)}. No order is needed this week; "
                f"it will be reviewed again next week.{extra}")
    return f"Covered: stock stays above the safety level of {rec.safety_units:,} through week {C.HORIZON}. No action needed."
