"""Streamlit AppTest: end-to-end UI flows on the real app (Recorded demo mode, no network)."""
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


def metrics(at):
    return {m.label: m.value for m in at.metric}


def md(at):
    return " ".join(m.value for m in at.markdown)


def test_default_screen_states_problem_and_kpis(app):
    assert "Replenishment exceptions" in md(app) and "Synthetic demo data" in md(app)
    m = metrics(app)
    assert m["Act this week"] == "4" and m["Stockout risk"] == "1" and m["Order value"] == "$4,845" and m["Review"] == "2"
    assert m["Forecast error"] == "13.8%"
    assert [x for x in app.metric if x.label == "Forecast error"][0].delta == "naive 22.7%"
    df = app.dataframe[0].value.data if hasattr(app.dataframe[0].value, "data") else app.dataframe[0].value
    assert df["Action"].iloc[0] == "EXPEDITE" and app.selectbox(key="sku_pick").value == df["SKU"].iloc[0]


def test_guided_supplier_delay_confirm_undo_by_reset(app):
    at = app
    at.button(key="demo_0").click().run()
    assert "PO-2011" in at.text_area(key="note").value
    at.button(key="extract").click().run()
    assert "VALIDATED IN PYTHON" in md(at) and "RECORDED" in md(at)
    at.button(key="confirm").click().run()
    assert not at.exception
    assert at.selectbox(key="sku_pick").value == "HG-001"
    assert metrics(at)["Order value"] == "$6,333" and metrics(at)["Act this week"] == "5"
    assert "PLANNER-CONFIRMED SCENARIO" in md(at) and "AI-WRITTEN" in md(at) and "24 units" in md(at)
    at.button(key="reset").click().run()
    assert at.session_state["changes"] == [] and metrics(at)["Order value"] == "$4,845"


def test_short_shipment_changes_quantity(app):
    at = app
    at.button(key="demo_1").click().run()
    at.button(key="extract").click().run()
    at.button(key="confirm").click().run()
    ch = at.session_state["changes"][0]
    assert ch["po_line_id"] == "PO-2002" and ch["new_open_qty"] == 60 and ch["new_plan_week"] is None
    assert at.selectbox(key="sku_pick").value == "HG-004" and "132" in md(at)  # order 72 -> 132


def test_suspicious_note_blocked_without_model(app):
    at = app
    at.button(key="demo_3").click().run()
    at.button(key="extract").click().run()
    assert at.error and "not sent to the model" in at.error[0].value
    assert "model not called" in md(at) and "confirm" not in [b.key for b in at.button]


def test_vague_note_requires_selection(app):
    at = app
    at.button(key="demo_2").click().run()
    at.button(key="extract").click().run()
    btn = [b for b in at.button if b.key == "confirm_sel"][0]
    assert btn.disabled
    at.selectbox(key="sel_po").set_value("PO-2011").run()
    at.selectbox(key="sel_wk").set_value("4").run()
    at.button(key="confirm_sel").click().run()
    assert at.session_state["changes"][0]["new_plan_week"] == 4


def test_hand_check_numbers(app):
    at = app
    at.radio(key="dataset").set_value(HAND).run()
    at.selectbox(key="sku_pick").set_value("FX-01").run()
    at.button(key="demo_0").click().run()
    at.button(key="extract").click().run()
    at.button(key="confirm").click().run()
    before_after = [d.value for d in at.dataframe if "Before" in d.value.columns][0]
    row = before_after.set_index("")
    assert row.loc["Order now", "Before"] == "24 u" and row.loc["Order now", "After"] == "60 u"
    assert row.loc["Closing stock W3", "After"] == "-30"


def test_custom_note_without_recording_offers_file_workflow(app):
    at = app
    at.text_area(key="note").input("PO-2010 planters will arrive in week 6 now.").run()
    at.button(key="extract").click().run()
    assert any("No recorded answer" in i.value for i in at.info)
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
    assert "RECORDED DEMO" in md(at)


def test_dataset_switch_resets_scenario_and_promo_persists_across_rerun(app):
    at = app
    at.button(key="demo_4").click().run()  # promotion
    assert at.session_state["changes"][0]["kind"] == "promo" and at.selectbox(key="sku_pick").value == "HG-010"
    at.run()
    assert at.session_state["changes"] and at.selectbox(key="sku_pick").value == "HG-010"
    at.radio(key="dataset").set_value(HAND).run()
    assert at.session_state["changes"] == [] and not at.exception


def test_other_tabs_render(app):
    assert any("Calculation trace" in m.value for m in app.markdown)
    assert any(m.label == "WAPE, selected methods" for m in app.metric)
    assert any("Excel report reconciliation" in m.value and "22/22" in m.value for m in app.markdown)


def test_extract_focuses_item_and_guided_demo_restarts_from_baseline(app):
    at = app
    at.button(key="demo_0").click().run()
    at.button(key="extract").click().run()
    assert at.selectbox(key="sku_pick").value == "HG-001"
    at.button(key="confirm").click().run()
    assert at.session_state["changes"]
    at.button(key="demo_2").click().run()
    assert at.session_state["changes"] == [] and at.session_state["proposal"] is None
