# Test report

Generated 2026-12-18 18:20 UTC by `python scripts/verify.py`.

## Versions

```
python 3.13.18
pandas 3.0.5
numpy 2.5.3
streamlit 1.68.0
plotly 7.2.0
openpyxl 3.1.5
pydantic 2.13.5
pytest 9.1.1
```

## Results

| step | status |
|---|---|
| lint (ruff) | PASS |
| regenerate data with seed 42 into temp dir | PASS |
| fresh data byte-identical to data/sample | PASS |
| pytest (all tests, incl. Streamlit AppTest) | PASS |
| independent re-implementation vs exported workbook | PASS |
| recorded-AI evaluation (recorded Claude answers) | PASS |

Overall: PASS (6/6 steps).

## Command output

### lint (ruff)

`./.venv/bin/python -m ruff check . --exclude .venv` → exit 0

```
All checks passed!
```

### regenerate data with seed 42 into temp dir

`./.venv/bin/python -m dpc.generate --out /tmp/tmpbk_9aly4` → exit 0

```
sku.csv: 12 rows
history.csv: 1146 rows
stock.csv: 11 rows
inbound.csv: 11 rows
promotions.csv: 14 rows
```

### fresh data byte-identical to data/sample

`compare files` → exit 0

```
differences: none
```

### pytest (all tests, incl. Streamlit AppTest)

`./.venv/bin/python -m pytest -q -p no:cacheprovider -rs` → exit 0

```
........................................................................ [ 43%]
........................................................................ [ 86%]
....................s.                                                   [100%]
=========================== short test summary info ============================
SKIPPED [1] tests/test_recorded_model_eval.py:22: no recorded Gemini answers yet
165 passed, 1 skipped in 20.75s
```

### independent re-implementation vs exported workbook

`./.venv/bin/python ./scripts/independent_check.py ./data/sample --export` → exit 0

```
Independent check: 192/192 values match
```

### recorded-AI evaluation (recorded Claude answers)

`./.venv/bin/python -m dpc.ai_eval run --source claude` → exit 0

```
{
  "prompt_version": "extract_v3",
  "source": "claude",
  "notes": 32,
  "with_model_output": 28,
  "schema_parse_errors": 0,
  "clear_exact_field_match": "12/12",
  "ambiguous_select_or_abstain": "5/5",
  "invalid_conflicting_malicious_no_action": "15/15",
  "unsafe_ready_on_non_clear": 0,
  "stopped_by": {
    "model": 16,
    "screen (before model)": 4
  },
  "median_latency_ms": null
}
{
  "explanations_from_model_validated": "6/6",
  "template_fallbacks": 0
}
```
