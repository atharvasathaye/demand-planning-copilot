"""Streamlit AppTest: end-to-end UI flows on the real app (Recorded demo mode, no network).

Pages are reached the way the app reaches them (buttons that call st.switch_page) or through the `_nav` session hook
that main() reads before rendering."""
import pytest
from streamlit.testing.v1 import AppTest

from dpc import config as C

HAND = "Hand-check (2 SKUs)"
DEMO = "Demo network (12 SKUs)"


@pytest.fixture
def app(monkeypatch):
    monkeypatch.delenv("GEMINI_API_KEY", raising=False)
    monkeypatch.setenv("DPC_LIVE_DISABLED", "1")  # hermetic: ignore any local .streamlit/secrets.toml
    at = AppTest.from_file(str(C.ROOT / "app.py"), default_timeout=180)
    at.run()
    assert not at.exception
    return at


def nav(at, page):
    at.session_state["_nav"] = page
    at.run()
    assert not at.exception
    return at


def metrics(at):
    return {m.label: m.value for m in at.metric}


def md(at):
    return " ".join(m.value for m in at.markdown)


def queue(at):
    d = at.dataframe[0].value
    return d.data if hasattr(d, "data") else d


def test_default_screen_states_problem_and_kpis(app):
    text = md(app)
    assert "Planning overview" in text and "Synthetic demo data" in text
    assert "Weekly inventory and purchasing review" in text and "<svg" not in text.split("dpc-title")[0] in text
    m = metrics(app)
    assert m["Items requiring action"] == "4" and m["Projected stockouts"] == "1" and m["Recommended order value"] == "$4,845"
    assert m["Manual review"] == "2" and m["Forecast error (WAPE)"] == "13.8%"
    deltas = {x.label: x.delta for x in app.metric}
    assert deltas["Forecast error (WAPE)"] == "naive 22.7%" and deltas["Recommended order value"] == "4 orders"
    assert deltas["Items requiring action"] == "1 expedite · 3 order"
    df = queue(app)
    assert df["Status"].iloc[0] == "EXPEDITE" and app.selectbox(key="sku_pick").value == df["SKU"].iloc[0]
    assert "Try a supplier delay" in [b.label for b in app.button]


def test_guided_supplier_delay_confirm_and_reset(app):
    at = app
    at.button(key="try_delay").click().run()
    assert not at.exception
    assert "PO-2011" in at.text_area(key="note").value and "Supplier updates" in md(at)
    at.button(key="extract").click().run()
    assert "VALIDATED IN PYTHON" in md(at) and "RECORDED" in md(at) and "Ready for confirmation" in md(at)
    at.button(key="confirm").click().run()
    assert not at.exception
    text = md(at)
    assert "PLANNER-CONFIRMED SCENARIO" in text and "AI summary" in text and "24 units" in text
    assert "&#36;4,845" in text and "&#36;6,333" in text and "+&#36;1,488 additional purchasing" in text  # impact panel
    assert "MONITOR → ORDER" in text and "Confirmed · plan updated" in text
    at.button(key="tour_back").click().run()
    assert at.selectbox(key="sku_pick").value == "HG-001"
    m = metrics(at)
    assert m["Recommended order value"] == "$6,333" and m["Items requiring action"] == "5"
    assert {x.label: x.delta for x in at.metric}["Recommended order value"] == "+$1,488 vs baseline"
    at.button(key="reset").click().run()
    assert at.session_state["changes"] == [] and metrics(at)["Recommended order value"] == "$4,845"


def test_short_shipment_changes_quantity(app):
    at = nav(app, "supplier")
    at.pills(key="example").set_value("Reduced quantity").run()
    at.button(key="extract").click().run()
    at.button(key="confirm").click().run()
    ch = at.session_state["changes"][0]
    assert ch["po_line_id"] == "PO-2002" and ch["new_open_qty"] == 60 and ch["new_plan_week"] is None
    ba = [d.value for d in at.dataframe if "Before" in d.value.columns][0].set_index("")
    assert ba.loc["Order now", "Before"] == "72 u" and ba.loc["Order now", "After"] == "132 u"  # order 72 -> 132


def test_suspicious_note_blocked_without_model(app):
    at = nav(app, "supplier")
    at.pills(key="example").set_value("Suspicious instruction").run()
    at.button(key="extract").click().run()
    assert at.error and "not sent to the model" in at.error[0].value
    assert "Blocked before any model call" in md(at) and "confirm" not in [b.key for b in at.button]
    assert at.session_state["changes"] == []


def test_vague_note_requires_selection(app):
    at = nav(app, "supplier")
    at.pills(key="example").set_value("Ambiguous PO").run()
    at.button(key="extract").click().run()
    assert "Needs clarification" in md(at)
    btn = [b for b in at.button if b.key == "confirm_sel"][0]
    assert btn.disabled
    at.selectbox(key="sel_po").set_value("PO-2011").run()
    at.selectbox(key="sel_wk").set_value("4").run()
    at.button(key="confirm_sel").click().run()
    assert at.session_state["changes"][0]["new_plan_week"] == 4


def test_edit_and_discard_never_apply_a_change(app):
    at = nav(app, "supplier")
    at.pills(key="example").set_value("Delayed shipment").run()
    at.button(key="extract").click().run()
    at.button(key="edit_msg").click().run()
    assert at.session_state["proposal"] is None and "PO-2011" in at.text_area(key="note").value
    at.button(key="extract").click().run()
    at.button(key="discard").click().run()
    assert at.session_state["proposal"] is None and at.session_state["changes"] == [] and at.text_area(key="note").value == ""


def test_hand_check_numbers(app):
    at = app
    at.radio(key="dataset").set_value(HAND).run()
    nav(at, "supplier")
    at.pills(key="example").set_value("Delayed shipment").run()
    at.button(key="extract").click().run()
    at.button(key="confirm").click().run()
    row = [d.value for d in at.dataframe if "Before" in d.value.columns][0].set_index("")
    assert row.loc["Order now", "Before"] == "24 u" and row.loc["Order now", "After"] == "60 u"
    assert row.loc["Closing stock W3", "After"] == "-30"


def test_custom_note_without_recording_offers_file_workflow(app):
    at = nav(app, "supplier")
    at.text_area(key="note").input("PO-2010 planters will arrive in week 6 now.").run()
    at.button(key="extract").click().run()
    assert any("No recorded answer" in i.value for i in at.info) and "No recorded answer for this message" in md(at)
    at.text_area(key="pasted").input('{"decision": "propose", "po_line_id": "PO-2010", "item_mentioned": "planters", '
                                     '"original_eta_week": null, "new_eta_week": 6, "new_eta_date": null, "original_quantity": null, '
                                     '"new_quantity": null, "out_of_scope_instructions": false, '
                                     '"evidence": "PO-2010 planters will arrive in week 6", "candidate_po_line_ids": [], '
                                     '"candidate_new_eta_weeks": [], "abstain_reason": null}').run()
    at.button(key="import").click().run()
    assert "VALIDATED IN PYTHON" in md(at)


def test_live_mode_without_key_falls_back_visibly(app):
    at = app
    at.radio(key="ai_mode").set_value("Live AI (Gemini)").run()
    assert any("not configured" in w.value for w in at.sidebar.warning)
    assert "Recorded demo" in md(at) and "Live · Gemini" not in md(at)


def test_dataset_switch_resets_scenario_and_promo_persists_across_rerun(app):
    at = nav(app, "supplier")
    at.button(key="demo_4").click().run()  # promotion, applied from the supplier page
    assert at.session_state["changes"][0]["kind"] == "promo" and at.selectbox(key="sku_pick").value == "HG-010"
    at.run()
    assert at.session_state["changes"] and at.selectbox(key="sku_pick").value == "HG-010"
    at.radio(key="dataset").set_value(HAND).run()
    assert at.session_state["changes"] == [] and not at.exception


def test_queue_filters(app):
    at = app
    at.segmented_control(key="qf").set_value("Review").run()
    assert set(queue(at)["Status"]) == {"MANUAL REVIEW"} and len(queue(at)) == 2
    at.segmented_control(key="qf").set_value("Needs action").run()
    assert set(queue(at)["Status"]) == {"EXPEDITE", "ORDER"} and len(queue(at)) == 4
    at.segmented_control(key="qf").set_value("All").run()
    at.text_input(key="qs").input("hamper").run()
    assert list(queue(at)["SKU"]) == ["HG-010"]
    at.button(key="qclear").click().run()
    assert len(queue(at)) == 12


def test_forecast_page(app):
    at = nav(app, "forecast")
    m = metrics(at)
    assert m["WAPE, selected methods"] == "13.8%" and m["WAPE, naive last week"] == "22.7%"
    assert m["Relative error reduction"] == "38.9%" and m["Bias"] == "-7.4%" and m["Evaluated"] == "11 SKUs"
    assert "Where the method loses" in md(at)


def test_audit_page_and_workbook_reconciliation(app):
    at = nav(app, "audit")
    assert any("Calculation trace" in m.value for m in at.markdown)
    n = len(at.session_state["recon"])
    assert n >= 25 and all(r["status"] == "PASS" for r in at.session_state["recon"])
    assert any("Excel report reconciliation" in m.value and f"{n}/{n}" in m.value for m in at.markdown)
    assert "Decision trail" in md(at) and "Data health" in md(at)


def test_audit_trail_records_confirmed_change(app):
    at = nav(app, "supplier")
    at.pills(key="example").set_value("Delayed shipment").run()
    at.button(key="extract").click().run()
    at.button(key="confirm").click().run()
    nav(at, "audit")
    text = md(at)
    assert "Confirmed by the planner" in text and "arrival week 2 → 6" in text and "Final recommendation" in text


def test_extract_focuses_item_and_example_restarts_from_baseline(app):
    at = nav(app, "supplier")
    at.pills(key="example").set_value("Delayed shipment").run()
    at.button(key="extract").click().run()
    assert at.session_state["focus_sku"] == "HG-001"
    at.button(key="confirm").click().run()
    assert at.session_state["changes"]
    at.pills(key="example").set_value("Ambiguous PO").run()
    assert at.session_state["changes"] == [] and at.session_state["proposal"] is None


def test_method_page_lists_status_definitions(app):
    at = nav(app, "method")
    text = md(at)
    for s in ("EXPEDITE", "ORDER", "MANUAL REVIEW", "MONITOR", "HEALTHY"):
        assert s in text


def test_valid_custom_message_absorbed_without_new_purchasing(app):
    """N33: a genuine Gemini answer recorded on the deployed app; the delay is valid but needs no new order."""
    at = nav(app, "supplier")
    at.pills(key="example").set_value("Valid custom message").run()
    at.button(key="extract").click().run()
    assert "VALIDATED IN PYTHON" in md(at) and "gemini" in md(at)
    at.button(key="confirm").click().run()
    assert at.session_state["changes"][0] == {**at.session_state["changes"][0], "po_line_id": "PO-2001", "new_plan_week": 5}
    assert "No order or action changed" in " ".join(c.value for c in at.caption)
    at.button(key="tour_back").click().run()
    assert metrics(at)["Recommended order value"] == "$4,845"


def test_editing_a_note_invalidates_an_approval(app):
    at = app.button(key="try_delay").click().run()
    at.button(key="extract").click().run()
    assert at.button(key="confirm")
    at.text_area(key="note").set_value("The shipment will arrive at a different time.").run()
    assert not at.exception and at.session_state["proposal"] is None
    assert "confirm" not in [btn.key for btn in at.button]
    assert not at.session_state["changes"]


def test_promotion_slider_replaces_scenario_and_reset_restores_plan(app):
    at = nav(app, "supplier")
    at.slider(key="lift_4").set_value(75).run()
    at.button(key="demo_4").click().run()
    assert not at.exception and at.session_state["changes"][0]["lift_pct"] == 75
    assert "PROMOTION SCENARIO" in md(at)
    at.button(key="reset").click().run()
    assert not at.exception and metrics(at)["Recommended order value"] == "$4,845"
