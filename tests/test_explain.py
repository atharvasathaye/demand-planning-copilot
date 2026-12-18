import json

from dpc import config as C
from dpc import explain
from dpc.pipeline import build_plan, fit_models
from dpc.scenario import MovePO, apply_changes


def facts_for(b, po="PO-104", wk=4):
    m = fit_models(b)
    base = build_plan(b, m).recs["FX-01"]
    scen = build_plan(apply_changes(b, [MovePO(po_line_id=po, new_plan_week=wk)]), m).recs["FX-01"]
    old = C.future_week_index(b.inbound.set_index("po_line_id").loc[po, "eta_week"])
    return explain.build_facts(base, scen, po, old, wk)


def raw(*sents):
    return json.dumps({"sentences": [{"text": t, "fact_ids": ids} for t, ids in sents]})


OK = ("The proposed order increases from {F_ORDER_BASE} to {F_ORDER_SCEN}.", ["F_ORDER_BASE", "F_ORDER_SCEN"])


def test_facts_are_computed_values(fixture_bundle):
    f = facts_for(fixture_bundle)
    assert f["F_ORDER_BASE"].value == "24 units" and f["F_ORDER_SCEN"].value == "60 units"
    assert f["F_CLOSE_SCEN"].value == "-30 units" and f["F_ORDER_DELTA"].direction == "up"


def test_recorded_explanation_passes_and_binds_numbers(fixture_bundle):
    r = explain.explain(facts_for(fixture_bundle))
    assert r["used"] == "model" and "RECORDED" in r["source"]
    assert "24 units" in r["text"] and "60 units" in r["text"] and "-30 units" in r["text"]


def test_valid_stub_passes(fixture_bundle):
    chk = explain.validate(raw(OK), facts_for(fixture_bundle))
    assert chk.ok and chk.rendered == "The proposed order increases from 24 units to 60 units."


def test_NEGATIVE_CONTROLS_rejected_and_template_used(fixture_bundle):
    """TEST-ONLY injected bad explanations."""
    f = facts_for(fixture_bundle)
    bad = {
        "raw number": raw(("Order {F_ORDER_SCEN}, up from 24.", ["F_ORDER_SCEN"]), OK),
        "unknown id": raw(("Order {F_ORDER_X} now.", ["F_ORDER_X"]), OK),
        "ids mismatch": raw(("Order is {F_ORDER_SCEN}.", ["F_ORDER_BASE"]), OK),
        "direction": raw(("The proposed order decreases from {F_ORDER_BASE} to {F_ORDER_SCEN}.", ["F_ORDER_BASE", "F_ORDER_SCEN"])),
        "balance direction": raw(("The projected balance rises to {F_CLOSE_SCEN}.", ["F_CLOSE_SCEN"]), OK),
        "savings claim": raw(("This saves money.", []), OK),
        "missing required": raw(("{F_PO} moved.", ["F_PO"])),
        "not json": "Sure! Here's an explanation.",
        "currency": raw(("Spend is $ {F_SPEND_SCEN}.", ["F_SPEND_SCEN"]), OK),
    }
    for name, r in bad.items():
        chk = explain.validate(r, f)
        assert not chk.ok, name
        out = explain.explain(f, mode="stub", raw=r)
        assert out["used"] == "template" and out["text"] == explain.template(f), name


def test_direction_check_is_per_clause(fixture_bundle):
    f = facts_for(fixture_bundle)
    r = raw(("The closing balance falls to {F_CLOSE_SCEN}, so the order rises to {F_ORDER_SCEN} from {F_ORDER_BASE}.",
             ["F_CLOSE_SCEN", "F_ORDER_SCEN", "F_ORDER_BASE"]))
    assert explain.validate(r, f).ok


def test_unchanged_case_template(fixture_bundle):
    f = facts_for(fixture_bundle, "PO-105", 7)
    assert f["F_ORDER_DELTA"].direction == "none"
    assert "does not change" in explain.template(f)
    assert explain.explain(f)["used"] == "model"
