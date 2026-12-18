import re

from dpc import config as C
from dpc.narrative import why


def test_narratives_only_use_computed_numbers(sample_plan):
    for rec in sample_plan.recs.values():
        text = why(rec)
        assert "None" not in text and "((" not in text
        allowed = set()
        for v in (rec.order_units, rec.safety_units, rec.case_pack, rec.peak_backlog_units, rec.close_at_arrival,
                  rec.first_stockout_week, rec.first_safety_breach_week, rec.arrival_week, C.HORIZON,
                  rec.order_units // rec.case_pack if rec.case_pack else None, round(rec.order_spend_usd)):
            if v is not None:
                allowed.add(f"{v:,}")
        for w in range(1, C.HORIZON + 1):
            allowed.add(f"{C.future_week_date(w):%d}")
        nums = re.findall(r"-?\d+(?:,\d{3})*", text.replace(rec.product, ""))
        if rec.action == "MANUAL REVIEW":
            continue
        assert all(n in allowed for n in nums), (rec.sku, text, nums)


def test_expedite_text_mentions_runout_and_order(sample_plan):
    t = why(sample_plan.recs["HG-003"])
    assert "runs out in week 2" in t and "552 units" in t and "423 units" in t
