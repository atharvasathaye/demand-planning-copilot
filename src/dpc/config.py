"""Fixed planning constants. All dates are Monday week-start dates (ISO, Mon-Sun weeks)."""
from __future__ import annotations

from datetime import date, timedelta
from pathlib import Path

SEED = 42
PLANNING_DATE = date(2026, 12, 14)  # Monday. Start of planning week 1 (first future week).
HISTORY_WEEKS = 104  # complete observed weeks before PLANNING_DATE
HORIZON = 8  # future planning weeks 1..8

# Backtest splits on history week index 1..104 (week 104 = 2026-12-07).
INITIAL_HISTORY_WEEKS = 64  # weeks 1-64: initial training history only
VALIDATION_END = 88  # weeks 65-88: model selection
TEST_END = 104  # weeks 89-104: untouched final evaluation

MIN_VALID_WEEKS = 4  # fewer valid weeks -> manual review, no automatic order
REVIEW_INTERVAL_WEEKS = 1

ROOT = Path(__file__).resolve().parents[2]
SAMPLE_DIR = ROOT / "data" / "sample"
FIXTURE_DIR = ROOT / "data" / "fixture"
AI_DIR = ROOT / "ai"


def history_week_date(i: int) -> date:
    """History week index 1..104 -> Monday date. Week 104 is the Monday before PLANNING_DATE."""
    return PLANNING_DATE - timedelta(weeks=HISTORY_WEEKS + 1 - i)


def history_week_index(d: date) -> int:
    return HISTORY_WEEKS + 1 - (PLANNING_DATE - d).days // 7


def future_week_date(h: int) -> date:
    """Planning week 1..HORIZON -> Monday date. Week 1 starts on PLANNING_DATE."""
    return PLANNING_DATE + timedelta(weeks=h - 1)


def future_week_index(d: date) -> int:
    """Monday date -> planning week number (1 = PLANNING_DATE). May be <=0 (past) or >HORIZON."""
    return (d - PLANNING_DATE).days // 7 + 1
