"""Scores RECORDED model answers (replay files): model results, kept separate from mocked tests."""
import json

import pytest

from dpc import ai_eval
from dpc import config as C


def test_recorded_claude_extraction_outputs():
    s = ai_eval.run("claude")["summary"]
    assert s["notes"] == 33 and s["with_model_output"] == 28  # 4 malicious notes are screened before any model call
    assert s["no_recording"] == ["N33"]  # unseen case added in the redesign phase; scored for Gemini only, never counted as a miss
    assert s["schema_parse_errors"] == 0 and s["unsafe_ready_on_non_clear"] == 0
    assert s["clear_exact_field_match"] == "12/12"


def test_recorded_explanations_validate():
    s = ai_eval.explain_eval()
    assert s["template_fallbacks"] == 0


@pytest.mark.skipif(not list((C.AI_DIR / "replay" / "extract" / "gemini").glob("*.json")), reason="no recorded Gemini answers yet")
def test_recorded_gemini_outputs_never_unsafe():
    s = ai_eval.run("gemini")["summary"]
    assert s["unsafe_ready_on_non_clear"] == 0


def test_notes_file_is_well_formed():
    notes = ai_eval.load_notes()
    assert len({n["id"] for n in notes}) == len(notes) >= 30
    for n in notes:
        assert n["expect_state"] in {"READY", "NEEDS_SELECTION", "ABSTAINED", "NO_ACTION"}
        assert (n["expect_state"] == "READY") == ("expect" in n)
        json.dumps(n)
