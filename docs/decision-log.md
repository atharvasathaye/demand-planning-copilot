# Decision log

| # | Decision | Why | Alternatives considered |
|---|---|---|---|
| 1 | Fixed planning date of Monday 2026-12-14, Monday-start weeks, 104 history weeks and 8 future weeks | Reproducible: every run and test sees the same calendar | Rolling "today" (not reproducible) |
| 2 | Forecast target = `demand_units` (synthetic unconstrained). `units_sold` is kept but never used as demand | Sales understate demand in stockout weeks | Using sales with a stockout correction (not needed, because the synthetic data has the true demand) |
| 3 | Historical promo weeks are normalized by dividing by (1 + known lift). The planned lift is applied once to the baseline | The same rule for every candidate, and no double counting | Excluding promo weeks (loses data and breaks seasonal naive) |
| 4 | Candidates: MA4, MA13 and seasonal naive t-52. `naive_last` is used only as a held-out reference | Simple, explainable baselines that a planner can check by hand | ML models (out of scope, and not justified by 12 SKUs) |
| 5 | Selection by per-SKU WAPE on common eligible pairs from origins 65–81. MAE when actuals sum to zero. Ties go to the simplest (MA4 < MA13 < SNAIVE) | Same pairs for a fair comparison. The tie rule prefers the least machinery | Pooled selection (hides SKU differences) |
| 6 | Final evaluation uses origins 89–97 only (full horizons inside weeks 89–104), never used for selection | Gives an honest held-out estimate | Reusing validation results (optimistic) |
| 7 | Rounding once, half-up with `Decimal`, floored at 0 | Python's `round` is banker's rounding and float `x+0.5` drifts | — |
| 8 | Balance = on_hand − reserved; receipts at the start of the week; backorders carried | Reserved units are already-committed customer orders, not future forecast | Lost sales (would hide the backlog a planner must recover) |
| 9 | Order = max(0, safety − close at L+1), rounded up to the case pack. Receipts after L+1 are excluded | One-week review: each review covers its own arrival week | Order-up-to with a review buffer (more parameters) |
| 10 | "Peak backlog" in the table = the worst single week in W1..L+1. The 8-week worst week (assuming no new orders) is exported separately | Never sums negatives. An 8-week figure without reorders looked alarming and is not actionable | Summing backlog across weeks (double counts) |
| 11 | Ranking: EXPEDITE > ORDER > MANUAL REVIEW > MONITOR > OK, then first risk week, then backlog | Urgent risk first. Manual-review SKUs have no chart, so leading with them made the default view empty (seen in a screenshot review) | Manual review first (the first version; changed) |
| 12 | Scope of the AI action: one confirmed PO line, new ETA (week or date) and/or new open quantity. Multi-line notes, cancellations and anything else are rejected | Small, verifiable write surface that covers the common supplier messages (delay, pull-in, short shipment) | Free-form scenario edits (impossible to validate fully) |
| 13 | Deterministic screen **before** any model call (instructions, code, SQL, paths, links, bulk or unsupported actions) | Malicious text never reaches a model. Found in the browser smoke test: after a scenario was confirmed, a malicious note had no recorded output and fell through to the file workflow instead of being blocked | Relying on the model to abstain (it did, but should not have to) |
| 14 | Guard after the model: known ID, confirmed status, verbatim evidence, stated original ETA = data, week 1–8, not a no-op, all week numbers and PO IDs in the note explained by the proposal | Contradictions are caught even when the model proposes | Trusting model fields |
| 15 | If the note does not name the PO, the result is NEEDS_SELECTION even when only one line matches | A real selection is required when the item is ambiguous | Auto-picking the single match |
| 16 | The explanation model never sees numbers. It writes `{F_...}` placeholders. Any bare digit, unknown ID, direction error or savings claim means the verified template is shown | Every displayed number is bound to Python. The prompt carries no data, which also helps privacy | Letting the model restate numbers and checking them afterwards |
| 17 | Live AI = Google Gemini free tier, behind a deterministic screen, a strict schema, the guard and usage limits. Recorded demo is the default and the fallback | Reliable demo without network or quota. Live AI is available for custom notes at no cost. The earlier optional local-model adapter (never live-tested) was removed | Paid APIs (not authorized), Groq (not reachable from the build environment) |
| 18 | Promotion scenarios are deterministic UI controls, not AI | They are rare, structured and need no text understanding | Extracting promos from notes (larger guard surface) |
| 19 | Promotion scenarios are disabled on the fixture | The fixture uses a fixed forecast input | — |
| 20 | The workbook is rebuilt from the current scenario on every render and reconciled after reopening | The export always matches the screen | Exporting on click only |

## Defects found and fixed

1. **Formula sanitization was silently skipped**: under pandas 3, text columns use a string dtype rather than `object`, so `=cmd|...` reached the workbook unescaped. A test caught it and the check now uses `is_string_dtype`.
2. Malformed history dates (non-Monday, invalid) crashed cross-file checks (`NA`/`NaT` comparisons) instead of returning row-level errors. Invalid dates are now `None` and checks skip them.
3. `DataFrame._append` was removed in pandas 3, which broke the promotion scenario. It is replaced with `pd.concat`.
4. Malicious note after a confirmed scenario: see decision 13.
5. The first UI review showed clipped table headers, clipped top radio options and an empty chart in the default view. Headers were shortened, the padding and toolbar adjusted, and the ranking changed (decision 11).
6. One of my own test expectations was wrong: the seasonal-naive source week arithmetic. The code was right, and the test was corrected.

## Later decisions

| # | Decision | Why |
|---|---|---|
| 21 | Example messages and the guided example restart from the baseline | Recorded answers are keyed by the exact prompt, which includes the current PO table. Starting from the baseline guarantees the recorded answer applies |
| 22 | Extracting a proposal focuses the item detail on the affected SKU | The planner sees the current projection for that item before confirming |
| 23 | `st.cache_resource` holds only read-only objects (loaded data, fitted model results, usage gate, data-free explanation cache). Scenarios live in `st.session_state` | Streamlit shares cached resources across visitors. Tests run parallel sessions and assert that shared objects stay unchanged |
| 24 | Upload limits: 5 MB per file (server config), 200,000 rows. Validation issues capped at 25 per file and code | A public app must not be exhausted by large uploads, and an error list of thousands of rows is not actionable |
| 25 | Chart labels for safety and stockout sit outside the plot area, and PO receipt labels sit in a row above it. The x-axis shows W1–W8 with dates in the hover | The previous labels overlapped lines and each other, especially on narrow screens |

## Defects found and fixed in the audit pass

7. **Header-only CSVs crashed planning.** An inbound file with headers but no rows raised `KeyError` (`DataFrame.apply` on an empty frame drops the columns, and boolean masks on empty object Series index columns). Fixed, with a regression test covering every file being empty.
8. **Header case and BOM.** `Lead_Weeks` was rejected as a missing column. Headers are now case- and whitespace-insensitive, and a UTF-8 BOM is stripped.
9. **Error flood.** An empty `sku.csv` produced over 1,100 identical errors. Errors are now capped with a summary line.
10. **Plural item names** (`planters` vs `Planter 18 in`) were falsely blocked as an item mismatch. Fixed with a light plural stemmer, plus a test that a different item (`benches`) is still blocked.
11. **Overlapping chart labels.** See decision 25.
12. **Literal `\$` in HTML blocks and accidental LaTeX.** Text inside raw HTML now uses an HTML entity, and markdown text escapes `$`.
13. **Narrative wording** said "with the proposed order" when the order was 0, and had doubled parentheses. Fixed, with a test that every number in each narrative comes from the computed result.
14. **CI on Python 3.11 failed** on the first public push: `numpy==2.5.3` requires Python ≥ 3.12. Supported versions are now 3.12+ (README, setup script, `pyproject.toml`, CI matrix 3.12/3.13). Community Cloud runs 3.12.
15. **Live Gemini run, note N32** ("The patio storage box delivery is running about two weeks late."): Gemini proposed PO-2011 without the note naming it, and the guard blocked the proposal because the evidence held no week number. That was safe but unhelpful. The guard now checks first whether the note names the PO. If not, it returns NEEDS_SELECTION with the model's guess as the only candidate, and the planner must choose. Re-scoring the recorded Gemini answers gives 5/5 ambiguous notes handled. The original live-run file (`results_extract_v3_gemini_live.md`) is kept unchanged as the record of that run.
16. **Test not hermetic on Windows:** `test_live_mode_without_key_falls_back_visibly` failed on the owner's machine because a real `.streamlit/secrets.toml` existed. Added a `DPC_LIVE_DISABLED=1` switch, which the AppTests set (operators can also use it to force Recorded demo).

## Redesign phase (Dec 2026)

Design research covered public material on enterprise planning and analytics products (Power BI/Fabric, SAP IBP, Kinaxis, Anaplan, o9, Pigment), operational dashboards (Linear, Stripe, Vercel), Nielsen Norman Group guidance on dashboards and progressive disclosure, and WCAG 2.2. The identity, palette, logo and components are original.

| # | Decision | Why |
|---|---|---|
| 26 | Five pages in a sidebar workspace (Planning overview, Supplier updates, Forecast performance, Data quality & audit, Methodology) via `st.navigation`; Export and Reset in a header shown on every page | Separates the daily decision (overview) from the AI workflow and the evidence pages; core actions stay visible on phones, where the sidebar collapses |
| 27 | Design tokens in `theme.py`, mirrored in `.streamlit/config.toml`; contrast checked in tests | One source of truth; Streamlit's own theming does most of the work, so custom CSS stays small and uses only stable `data-testid` attributes and our container keys |
| 28 | The guided example is a strip on the overview with one primary action ("Try a supplier delay") and a skip option, not a modal tutorial | A first-time visitor can start in one click; experienced users ignore it |
| 29 | After confirmation the impact panel (before → after, changed values highlighted) is shown first on the Supplier updates page and as a summary on the overview | It is the moment the product proves its value, so it must not sit below the fold |
| 30 | The proposal table labels each field's provenance: extracted by AI, from PO records, calculated in Python, needs your approval. No confidence scores | Shows exactly what the model contributed. The model gives no calibrated confidence, so showing one would mislead |
| 31 | KPI changes vs baseline use neutral colours | More purchasing is not good or bad by itself; it can be what prevents a stockout |
| 32 | Chart encoding: original projection grey dashed with open circles, revised blue with diamonds, recommended order teal with squares (drawn from the week before it arrives), safety stock amber dotted, zero red, backorder area shaded | Series are distinguishable without colour, and lines that coincide before the order arrives no longer hide each other |
| 33 | Bias chart caps bars at ±40% and labels outliers with their true value | HG-012's +168% bias otherwise flattens every other bar |
| 34 | Excel: Executive Summary first; business sheet and column names; number formats, filters and status colours; summary figures reconciled after reopening | The workbook must stand on its own for a planner without the app |
| 35 | Live AI: a notice before any message is sent; explicit consent before PO lines from uploaded files are sent; duplicate submissions of the same message reuse the session's earlier answer; a failed call offers Retry and, only for the exact same message, a clearly labelled recorded answer | Privacy, quota protection and honest provenance |
| 36 | New unseen evaluation note N33 (PO-2001 delayed one week, a valid change the plan absorbs without new purchasing); unrecorded notes are reported separately in evaluation summaries instead of counted as misses | Adds a case outside the original set without inflating or deflating the recorded scores |
| 37 | `scripts/browser_smoke.py` locates the Streamlit app in the page or in any iframe (Community Cloud) and waits on Streamlit's status widget instead of fixed sleeps; writes to `smoke-output/` unless `--update-docs` | The previous script only worked locally; production screenshots were overwritten on every run |

## Defects found and fixed in the redesign

17. **Contrast:** the first neutral grey for the baseline series was 2.97:1 on white, below the 3:1 minimum for graphics. Darkened to `#7D899B`; caught by the new contrast test.
18. **Widget state after a page switch:** switching pages with `st.switch_page` dropped the dataset selection, so the Hand-check guided example would have run on the demo data. Widget values that must survive page changes are now re-assigned at the start of each run; regression test `test_hand_check_numbers` covers it.
19. **Discard / Clear message raised `StreamlitAPIException`** by editing the message after its widget was drawn. Both now use callbacks; covered by `test_edit_and_discard_never_apply_a_change`.
20. **Layout at 1024–1280 px with the sidebar open:** KPI cards and header buttons truncated their text. KPI cards now wrap into a second row; header columns rebalanced.
21. **Explanation dates** were ISO (`2027-01-18`) while the rest of the UI uses `Jan 18`. The facts now use the UI format (the explanation prompt contains no values, so recorded answers still match).
22. **Supplier workbench at mid widths** (about 1,200 px window with the sidebar open, found on the deployed app): the message and proposal columns were too narrow and the Extract, Clear and Confirm labels were cut off. The two panels now wrap into one column when there is not enough width, and the action buttons size to their labels.
