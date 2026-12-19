"""Design tokens: WCAG 2.2 AA contrast for every text/background pair the UI uses."""
from dpc import theme as T


def test_text_contrast_aa():
    for fg in (T.TEXT, T.TEXT_2, T.TEXT_3):
        for bg in (T.SURFACE, T.BG):
            assert T.contrast(fg, bg) >= 4.5, (fg, bg, T.contrast(fg, bg))


def test_status_badges_aa():
    for label, (bg, fg) in T.STATUS.items():
        assert T.contrast(fg, bg) >= 4.5, (label, T.contrast(fg, bg))


def test_source_chips_aa():
    for kind, (bg, fg, _) in T.SOURCE.items():
        assert T.contrast(fg, bg) >= 4.5, (kind, T.contrast(fg, bg))


def test_primary_button_and_semantic_colours():
    assert T.contrast("#FFFFFF", T.BLUE) >= 4.5
    for c in (T.SUCCESS, T.WARNING, T.CRITICAL, T.TEAL):
        assert T.contrast(c, T.SURFACE) >= 4.5
    assert T.contrast(T.NEUTRAL, T.SURFACE) >= 3.0  # graphics only (baseline series)


def test_every_status_has_definition():
    assert set(T.STATUS) == set(T.STATUS_DEFINITIONS)
    assert T.action_label("OK") == "HEALTHY" and T.action_label("ORDER") == "ORDER"
