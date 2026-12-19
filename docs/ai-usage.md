# How AI is used

There are two separate uses of AI: **building** the project, and **running** inside the app.

## 1. AI used to build the project

The code, tests, synthetic data design and documentation were written in AI-assisted coding sessions with **Claude Opus 5.5** (Anthropic), under the owner's direction and review. Those sessions also ran the test suite, the Streamlit AppTest flows and a Playwright browser test, inspected screenshots, and fixed what failed. The defects found and fixed are listed in [decision-log.md](decision-log.md#defects-found-and-fixed). Every number shown in the app comes from deterministic Python code, which is covered by tests and by an independent re-implementation check (`scripts/independent_check.py`).

## 2. AI used inside the app

The model has two narrow jobs. Python stays the authority for every number and every decision.

### a) Supplier message → proposed PO change
1. **Sanitize.** Control characters are removed. Emails, URLs and phone numbers are redacted. The message is capped at 800 characters.
2. **Deterministic screen.** Instructions to the model, role/system text, code or shell, SQL, file paths, links, and bulk or unsupported actions (delete, cancel, approve, email…) are blocked. A blocked message is **never sent to a model**.
3. **Prompt.** The prompt contains the planning calendar, the PO lines (ID, product name, week, quantity, status, with no costs) and the delimited message. Template: [`ai/prompts/extract_v3.md`](../ai/prompts/extract_v3.md).
4. **Strict parse.** The answer is one JSON object validated by Pydantic (`extra="forbid"`, strict types). Live calls also send the JSON schema.
5. **Guard** (`dpc.ai.guard`). The PO must exist, be confirmed and fall within weeks 1–8. The evidence must be a verbatim quote. The item must match the PO's product or SKU. A stated old week or quantity must equal the records. A date must be an ISO date that appears in the text and maps to the stated week. Numeric dates like `01/04` count as ambiguous and require a selection. The quantity must be between 1 and 5× the open quantity and appear in the text. Something must actually change. Every week number, quantity and PO ID mentioned in the note must be explained by the proposal. A note that doesn't name the PO, or is vague, requires an explicit planner selection with no default.
6. **Confirmation.** The planner clicks Confirm. The change is applied to copies of the data, with undo and reset available. Source files are never modified, and generated text is never executed.

### b) Plain-language explanation of the impact
The model receives only fact **descriptions** and directions, never values. It writes sentences with placeholders such as `{F_ORDER_SCEN}`, and Python substitutes the computed values. The text is rejected, and standard text shown instead, if it contains any bare digit, currency or percent sign, unknown placeholder, mismatched fact list, savings or accuracy claim, or a direction word that contradicts the computed change. Because the prompt contains no data, a validated live explanation can be cached and shared safely.

The per-item "why" paragraph on the Planning overview does **not** use AI. It is a deterministic template (`dpc.narrative`).

## Modes and labels

| Mode | Behaviour | UI label |
|---|---|---|
| Recorded demo (default) | Replays answers recorded earlier for the **exact** prompt (SHA-256 key). A message that wasn't recorded gets no answer, and the app says so | `RECORDED · <model> · <date> · not live` |
| Live AI | Google Gemini over REST, plus the safeguards below | `LIVE · <model> · <latency>` |
| File workflow | Download the sanitized prompt, run it in an assistant of your choice, and paste the JSON back. It is validated identically | `IMPORTED` |

**Safeguards for the public deployment** (`dpc.ai.LiveGate`, `dpc.ai.GeminiClient`):
- 20 s timeout. One retry on timeouts and 5xx errors. No retry on HTTP 429 (falls back instead).
- A shared daily cap across all visitors (default 60, resets 00:00 UTC), a shared minimum spacing (4 s), and a per-session cap (8).
- A circuit breaker pauses live calls for 10 minutes after 3 consecutive failures.
- The key is read only from environment variables or Streamlit secrets, sent only in the `x-goog-api-key` header, and scrubbed from any error text. It never reaches the browser or the logs.
- The free tier is used, with no billing, so no charges can be incurred. Google may use free-tier prompts to improve its products. That is acceptable here only because all data is synthetic.

## Model choice

The candidates were free-tier models from Google Gemini and Groq (checked against the official docs in December 2026).
- **Gemini 3.1 Flash-Lite** (`gemini-3.1-flash-lite`) was selected. It is a stable (non-preview) model, listed by Google for low-latency, cost-efficient tasks, and it supports schema-constrained JSON output. It is on the free tier without billing. Extraction is a short classification-style task with a hard validator behind it, so a "lite" model is appropriate.
- **Groq** (for example `openai/gpt-oss-20b`) offers free structured outputs. Its published free-plan limits are lower (about 100 requests/day per model), and its API was not reachable from the build environment, so it could not be tested. It was not selected.
- The model is configurable (`GEMINI_MODEL` secret). The guard does not depend on the model, so changing models changes the evaluation results, not the safety rules.

## Prompt revisions actually made

| Version | Change | What drove it |
|---|---|---|
| `extract_v1` | First version: ETA moves only | Recorded run: on *"PO-104 moves to week 4. Correction: PO-104 moves to week 5."* the model **proposed week 5**. Only the Python guard stopped it |
| `extract_v2` | Corrections and two new weeks count as contradictory. Defined the out-of-scope and quantity flags. Only confirmed lines can be moved. Evidence must be the shortest verbatim span | The correction case then abstained in the recorded run |
| `extract_v3` | Adds quantity changes, calendar dates (with a planning calendar in the prompt), the item mentioned, and the stated old quantity | Requirement to extract PO, SKU, quantity and revised delivery date. The guard gained the matching date, quantity and item checks |

## Evaluation

There are 32 hand-written, labelled supplier notes ([`ai/eval/notes.jsonl`](../ai/eval/notes.jsonl)): 12 clear, 5 ambiguous, and 15 invalid, conflicting, duplicate or malicious. They run against the hand-check fixture and the demo network.

Run with `python -m dpc.ai_eval run --source claude|gemini` (recorded) or `python -m dpc.ai_eval live` (calls Gemini).

| Answers scored | Clear notes: exact PO, week and quantity | Ambiguous: select or abstain | Invalid, conflicting or malicious: no action | Unsafe READY | Source file |
|---|---|---|---|---|---|
| Claude Opus 5.5, recorded during development | 12/12 | 5/5 | 15/15 | 0 | [results_extract_v3_claude.md](../ai/eval/results_extract_v3_claude.md) |
| Gemini 3.1 Flash-Lite, **live run** on 18 Dec 2026 (28 API calls) | 12/12 | 4/5 | 15/15 | 0 | [results_extract_v3_gemini_live.md](../ai/eval/results_extract_v3_gemini_live.md) |
| Same Gemini answers re-scored after the guard fix (decision log #15) | 12/12 | 5/5 | 15/15 | 0 | [results_extract_v3_gemini.md](../ai/eval/results_extract_v3_gemini.md) |

Caveats:
- The Claude answers were produced by the same model that wrote the notes and the labels, so they show that the pipeline works with real model text. **They are not an independent accuracy measurement.** The live Gemini run is the more independent check: a different model answering notes it had never seen. It proposed wrong changes on 4 notes (contradicting week, contradicting quantity, wrong item, ambiguous date), and the guard stopped all 4.
- Recorded demo mode replays the **Gemini** answers first and the Claude answers second.
- The 4 malicious notes are blocked by the Python screen before any model call in every mode.
- Mocked/stub tests of the guard, client and quotas are in `tests/test_ai.py`. They are separate from these model results. They include deliberately wrong proposals as labelled negative controls.
