from datetime import date

import pandas as pd
import pytest

from conftest import codes, mutate
from dpc import config as C
from dpc.generate import generate
from dpc.ingest import confirmed_receipts, load_from_bytes


def test_sample_and_fixture_are_valid(sample_bundle, fixture_bundle):
    assert sample_bundle.ok, sample_bundle.issues_frame()
    assert fixture_bundle.ok
    assert len(sample_bundle.sku) == 12
    # expected, explicit warnings (nothing silently filled)
    c = codes(sample_bundle)
    for code in ["MISSING_DEMAND", "MISSING_WEEKS", "OVERDUE_PO", "MISSING_SNAPSHOT"]:
        assert (code, "warning") in c


def test_history_dates_are_mondays_and_window(sample_bundle):
    h = sample_bundle.history
    assert all(d.weekday() == 0 for d in h["week"])
    assert h["week"].min() == C.history_week_date(1) == date(2024, 12, 16)
    assert h["week"].max() == C.history_week_date(104) == date(2026, 12, 7)
    assert C.PLANNING_DATE.weekday() == 0


def test_generator_reproducible(tmp_path, sample_files):
    generate(tmp_path)
    for name, content in sample_files.items():
        assert (tmp_path / f"{name}.csv").read_bytes() == content, f"{name}.csv differs on fresh regeneration"


def test_blank_demand_is_missing_not_zero(sample_bundle):
    h = sample_bundle.history
    row = h[(h["sku"] == "HG-006") & (h["week"] == C.history_week_date(70))]
    assert len(row) == 1 and pd.isna(row["demand_units"].iloc[0])
    assert (h["demand_units"] == 0).sum() > 0  # true zeros exist and are distinct


@pytest.mark.parametrize("name,fn,code", [
    ("sku", lambda d: d.drop(columns=["case_pack"]), "MISSING_COLUMNS"),
    ("sku", lambda d: pd.concat([d, d.iloc[[0]]]), "DUPLICATE_KEY"),
    ("sku", lambda d: d.assign(lead_weeks=d["lead_weeks"].where(d.index != 0, "7")), "OUT_OF_RANGE"),
    ("sku", lambda d: d.assign(case_pack=d["case_pack"].where(d.index != 0, "0")), "OUT_OF_RANGE"),
    ("sku", lambda d: d.assign(unit_cost_usd=d["unit_cost_usd"].where(d.index != 0, "inf")), "NOT_NUMBER"),
    ("sku", lambda d: d.assign(unit_cost_usd=d["unit_cost_usd"].where(d.index != 0, "nan")), "NOT_NUMBER"),
    ("sku", lambda d: d.assign(safety_units=d["safety_units"].where(d.index != 0, "")), "MISSING_VALUE"),
    ("sku", lambda d: d.assign(safety_units=d["safety_units"].where(d.index != 0, "2.5")), "NOT_INTEGER"),
    ("history", lambda d: pd.concat([d, d.iloc[[5]]]), "DUPLICATE_KEY"),
    ("history", lambda d: d.assign(week=d["week"].where(d.index != 3, "2025-13-01")), "BAD_DATE"),
    ("history", lambda d: d.assign(week=d["week"].where(d.index != 3, "2025/01/06")), "BAD_DATE"),
    ("history", lambda d: d.assign(week=d["week"].where(d.index != 3, "2025-01-07")), "NOT_MONDAY"),
    ("history", lambda d: d.assign(week=d["week"].where(d.index != 3, "2026-12-14")), "FUTURE_IN_HISTORY"),
    ("history", lambda d: d.assign(units_sold=d["units_sold"].where(d.index != 3, "")), "MISSING_VALUE"),
    ("history", lambda d: d.assign(demand_units=d["demand_units"].where(d.index != 3, "-1")), "OUT_OF_RANGE"),
    ("history", lambda d: d.assign(sku=d["sku"].where(d.index != 3, "ZZ-404")), "UNKNOWN_SKU"),
    ("history", lambda d: d.assign(promo_flag=d["promo_flag"].where(d.index != 3, "2")), "OUT_OF_RANGE"),
    ("history", lambda d: d.assign(promo_flag=d["promo_flag"].where(d.index != 3, "1")), "PROMO_LIFT_UNKNOWN"),
    ("stock", lambda d: d.assign(reserved=d["on_hand"].astype(int).add(1).astype(str).where(d.index == 0, d["reserved"])), "RESERVED_GT_ON_HAND"),
    ("stock", lambda d: d.assign(as_of=d["as_of"].where(d.index != 0, "2026-12-07")), "STALE_SNAPSHOT"),
    ("stock", lambda d: d.assign(on_hand=d["on_hand"].where(d.index != 0, "abc")), "NOT_INTEGER"),
    ("inbound", lambda d: d.assign(po_line_id=d["po_line_id"].where(d.index != 1, d["po_line_id"].iloc[0])), "DUPLICATE_KEY"),
    ("inbound", lambda d: d.assign(status=d["status"].where(d.index != 0, "shipped")), "BAD_STATUS"),
    ("inbound", lambda d: d.assign(open_qty=d["open_qty"].where(d.index != 0, "-5")), "OUT_OF_RANGE"),
    ("promotions", lambda d: pd.concat([d, d.iloc[[0]]]), "DUPLICATE_KEY"),
    ("promotions", lambda d: d.assign(planned_lift_pct=d["planned_lift_pct"].where(d.index != 0, "inf")), "NOT_NUMBER"),
])
def test_malformed_rows_rejected_with_row_level_errors(sample_files, name, fn, code):
    b = load_from_bytes(mutate(sample_files, name, fn), "bad")
    assert not b.ok
    errs = [i for i in b.errors if i.code == code]
    assert errs, b.issues_frame()
    assert all(e.message for e in errs)
    if code not in ("MISSING_COLUMNS", "PROMO_LIFT_UNKNOWN"):
        assert any(e.row is not None and e.row >= 2 for e in errs), "row number should point at the CSV line"


def test_missing_file_and_unreadable_csv(sample_files):
    files = dict(sample_files)
    files.pop("stock")
    b = load_from_bytes(files, "x")
    assert not b.ok and b.errors[0].code == "MISSING_FILE"
    files = dict(sample_files)
    files["sku"] = b'sku,product\n"unterminated,1\n'
    assert not load_from_bytes(files, "x").ok


def test_overdue_po_flagged_and_not_counted(sample_bundle):
    rec = confirmed_receipts(sample_bundle.inbound)
    assert "PO-2008" not in ",".join(rec["po_lines"])
    assert any(i.code == "OVERDUE_PO" and "PO-2008" in i.message for i in sample_bundle.issues)


def test_receipts_exclude_canceled_received_unconfirmed_and_aggregate(sample_bundle):
    rec = confirmed_receipts(sample_bundle.inbound)
    joined = ",".join(rec["po_lines"])
    for po in ["PO-2005", "PO-2006", "PO-2007", "PO-2009"]:  # canceled, received, unconfirmed, beyond horizon
        assert po not in joined
    hg4 = rec[(rec["sku"] == "HG-004") & (rec["plan_week"] == 2)]
    assert len(hg4) == 1 and int(hg4["receipt_units"].iloc[0]) == 180 and hg4["po_lines"].iloc[0] == "PO-2002, PO-2003"
    assert not rec.duplicated(["sku", "plan_week"]).any()
