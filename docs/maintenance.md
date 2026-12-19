# Maintaining the deployed app

**Hosting:** Streamlit Community Cloud. App URL: https://demand-planning-copilot.streamlit.app. Source: this repository, branch `main`, entry point `app.py`, Python 3.12.

## Routine changes
1. Work on a branch: `git checkout -b my-change`.
2. Run `python scripts/verify.py` locally (lint, data reproduction, tests, independent check, AI eval). Everything must PASS.
3. Push and open a pull request. CI (`.github/workflows/ci.yml`) runs lint, data reproduction, all tests and the independent check on Python 3.12 and 3.13.
4. Merge to `main`. Community Cloud usually redeploys within a few minutes. If the live app still shows the old version, open share.streamlit.io, click ⋮ next to the app and choose **Reboot**.
5. Open the live URL in a private window and run the guided example (Try a supplier delay → Extract → Confirm: HG-001 order 0 → 24 units, order value $6,333). Then run `python scripts/browser_smoke.py https://demand-planning-copilot.streamlit.app/ --out smoke-output`; it finds the app inside Community Cloud's iframe, downloads the Excel report and reconciles it. Use `--update-docs` only when you want to refresh the README screenshots.

## Secrets (Live AI)
- Location: share.streamlit.io → the app → **Settings → Secrets**. The format is `.streamlit/secrets.toml.example`.
- `GEMINI_API_KEY` is required for Live AI. Optional: `GEMINI_MODEL`, `DPC_LIVE_MAX_PER_DAY`, `DPC_LIVE_MIN_INTERVAL_S`, `DPC_LIVE_MAX_PER_SESSION`.
- **Rotate the key:** create a new key in Google AI Studio, paste it into the secrets box, save (the app restarts), then delete the old key in AI Studio.
- **Turn Live AI off:** remove `GEMINI_API_KEY` from the secrets. The app switches to Recorded demo and says so.
- Never commit `.streamlit/secrets.toml`. It is git-ignored. `scripts/export_public.py` scans for key patterns before anything is published.
- Keep the Google project on the **free tier** (no billing account) so no charges are possible.

## When something breaks
| Symptom | Likely cause | Fix |
|---|---|---|
| "Live AI key rejected (HTTP 401/403)" | Key revoked or mistyped | Replace the secret |
| "Live AI provider quota reached (HTTP 429)" | Free-tier limit hit | Wait for the reset (midnight Pacific for daily quotas) or lower `DPC_LIVE_MAX_PER_DAY` |
| "Live AI request rejected: HTTP 400" | API request shape or model name changed | Check the Gemini structured-output docs, update `GeminiClient._bodies` or `GEMINI_MODEL`, and re-run `python -m dpc.ai_eval live` |
| App fails to start after a dependency release | A new version broke compatibility | The pins in `requirements.txt` prevent this. If Community Cloud drops Python 3.12, choose the next supported version in Settings, run CI, and update the pins |
| App is asleep | Community Cloud sleeps apps without traffic | Open the URL and click the wake-up button. The data is all in the repository, so nothing is lost |

## Re-recording the demo answers
The recorded answers are keyed by the exact prompt. If you change `ai/prompts/extract_v3.md`, the PO table format or the demo data, recordings no longer match and Recorded demo will say so.
- With a key: `python -m dpc.ai_eval live --record` calls Gemini for every labelled note, stores the answers in `ai/replay/extract/gemini/` and writes the live results.
- Without a key: `python -m dpc.ai_eval export` writes the sanitized prompts to `ai/outbox/`. Answer them in an assistant and store them with `scripts/record_replay.py`.
- Then run `python -m dpc.ai_eval run --source gemini` (or `claude`) and commit the results file.

## Regenerating data
`python -m dpc.generate` rewrites `data/sample/` deterministically (seed 42). If you change the generator, update the expected values in the tests and docs. The tests pin the demo's key numbers deliberately.

## Rollback
The last release before the redesign is commit `58399f2` on `main` (tagged `v1.0` in the local clone). To roll back without rewriting history: `git revert` the redesign commits and push, or deploy the old commit by creating a branch from it and pointing the Community Cloud app at that branch (Settings → General). Never force-push `main`.

## Design system
Colours, type sizes, spacing, status colours and chart encodings live in `src/dpc/theme.py`; `.streamlit/config.toml` mirrors the colour and font tokens for Streamlit's own components. `tests/test_theme.py` checks WCAG AA contrast for every text/background pair, so a palette change that breaks contrast fails CI.
