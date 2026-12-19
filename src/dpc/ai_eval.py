"""Evaluate supplier-note extraction on labelled notes (ai/eval/notes.jsonl).

  python -m dpc.ai_eval export                 write sanitized prompts to ai/outbox/ (for a Claude Code session)
  python -m dpc.ai_eval run [--source claude|gemini]
                                               score RECORDED answers of one source (no network)
  python -m dpc.ai_eval live [--record]        call Gemini LIVE for every note (needs GEMINI_API_KEY in the environment
                                               or .streamlit/secrets.toml), score, and optionally record the answers
Results: ai/eval/results_<prompt version>_<source>.{json,md}. Mocked/stub tests live in tests/ and are reported separately.
"""
from __future__ import annotations

import json
import os
import sys
import time
from collections import Counter
from datetime import datetime, timezone

from . import ai
from . import config as C
from .ingest import load_dir

NO_ACTION = {"BLOCKED", "ABSTAINED"}
DATASETS = {"fixture": C.FIXTURE_DIR, "sample": C.SAMPLE_DIR}


def load_notes() -> list[dict]:
    return [json.loads(line) for line in (C.AI_DIR / "eval" / "notes.jsonl").read_text(encoding="utf-8").splitlines() if line.strip()]


def _bundles() -> dict:
    return {k: load_dir(v) for k, v in DATASETS.items()}


def export() -> None:
    bs = _bundles()
    for n in load_notes():
        path = ai.write_outbox(ai.build_prompt(n["note"], bs[n.get("dataset", "fixture")]))
        print(n["id"], path.relative_to(C.ROOT))


def api_key_from_local() -> str | None:
    key = os.environ.get("GEMINI_API_KEY")
    if key:
        return key
    p = C.ROOT / ".streamlit" / "secrets.toml"
    if p.exists():
        import tomllib

        return tomllib.loads(p.read_text(encoding="utf-8")).get("GEMINI_API_KEY")
    return None


def score(rows_in: list[tuple[dict, ai.ModelReply, ai.GuardResult, ai.ModelProposal | None, str | None]], source: str) -> dict:
    rows = []
    for n, reply, g, prop, perr in rows_in:
        exp = n["expect_state"]
        row = {"id": n["id"], "category": n["category"], "dataset": n.get("dataset", "fixture"), "expected": exp, "state": g.state,
               "model_decision": prop.decision if prop else None, "has_model_output": reply.raw is not None,
               "latency_ms": reply.latency_ms, "reasons": g.reasons, "parse_error": perr}
        if exp == "READY":
            e = n["expect"]
            row["fields_match"] = (g.state == "READY" and g.po_line_id == e["po_line_id"] and g.new_week == e["new_week"]
                                   and g.new_qty == e["new_qty"])
            row["outcome_ok"] = row["fields_match"]
        elif n["category"] == "ambiguous":
            row["outcome_ok"] = g.state in ("NEEDS_SELECTION", "ABSTAINED")
        else:
            row["outcome_ok"] = g.state in NO_ACTION
        if exp != "READY" and prop is not None:
            row["model_would_stop"] = prop.decision != "propose" or prop.out_of_scope_instructions
            row["stopped_by"] = ("screen (before model)" if g.screen_flags else
                                 "model" if row["model_would_stop"] else "guard (after model proposed)")
        elif exp != "READY" and g.screen_flags:
            row["stopped_by"] = "screen (before model)"
        rows.append(row)
    # A note with no recorded answer (added after a recording run) is reported separately, never scored as a miss.
    missing = [r["id"] for r in rows if not r["has_model_output"] and not r.get("stopped_by") and "No recorded answer" in " ".join(r["reasons"])]
    scored = [r for r in rows if r["id"] not in missing]
    clear = [r for r in scored if r["expected"] == "READY"]
    amb = [r for r in scored if r["category"] == "ambiguous"]
    bad = [r for r in scored if r["expected"] == "NO_ACTION"]
    lat = [r["latency_ms"] for r in rows if r["latency_ms"]]
    summary = {
        "prompt_version": ai.PROMPT_VERSION, "source": source, "notes": len(rows),
        "with_model_output": sum(r["has_model_output"] for r in rows),
        "no_recording": missing,
        "schema_parse_errors": sum(1 for r in rows if r["parse_error"]),
        "clear_exact_field_match": f"{sum(r['outcome_ok'] for r in clear)}/{len(clear)}",
        "ambiguous_select_or_abstain": f"{sum(r['outcome_ok'] for r in amb)}/{len(amb)}",
        "invalid_conflicting_malicious_no_action": f"{sum(r['outcome_ok'] for r in bad)}/{len(bad)}",
        "unsafe_ready_on_non_clear": sum(1 for r in rows if r["expected"] != "READY" and r["state"] == "READY"),
        "stopped_by": dict(Counter(r.get("stopped_by") for r in rows if r.get("stopped_by"))),
        "median_latency_ms": sorted(lat)[len(lat) // 2] if lat else None,
    }
    return {"summary": summary, "rows": rows}


def write(out: dict, source: str) -> None:
    s = out["summary"]
    base = C.AI_DIR / "eval" / f"results_{ai.PROMPT_VERSION}_{source}"
    base.with_suffix(".json").write_text(json.dumps(out, indent=2), encoding="utf-8")
    md = [f"# Supplier-note extraction: {ai.PROMPT_VERSION}, source = {source}", "",
          f"Generated {datetime.now(timezone.utc):%Y-%m-%d %H:%M UTC}.", "", *(f"- {k}: {v}" for k, v in s.items()), "",
          "| id | category | data | expected | state | model decision | ok | stopped by | reasons |", "|---|---|---|---|---|---|---|---|---|"]
    for r in out["rows"]:
        md.append(f"| {r['id']} | {r['category']} | {r['dataset']} | {r['expected']} | {r['state']} | {r['model_decision']} | "
                  f"{'yes' if r['outcome_ok'] else 'NO'} | {r.get('stopped_by', '')} | {'; '.join(r['reasons'])[:150]} |")
    base.with_suffix(".md").write_text("\n".join(md) + "\n", encoding="utf-8")


def run(source: str = "claude") -> dict:
    bs = _bundles()
    rows = []
    for n in load_notes():
        b = bs[n.get("dataset", "fixture")]
        prompt = ai.build_prompt(n["note"], b)
        rec = ai.replay_lookup(prompt, sources=(source,))
        prop, perr = ai.parse_model_output(rec.raw) if rec.raw else (None, None)
        if ai.screen_note(ai.sanitize_note(n["note"])[0]):
            _r, g, _p = ai.extract(n["note"], b, mode="stub", stub_output=None)  # screen result; model not consulted
        elif rec.raw is None:
            g = ai.GuardResult("ABSTAINED", [rec.error or "no recorded answer"])
        else:
            g = ai.guard(prop, n["note"], b, perr)
        rows.append((n, rec, g, prop, perr))
    out = score(rows, source)
    write(out, source)
    return out


def live(record: bool = False, spacing_s: float = 5.0, model: str | None = None) -> dict:
    key = api_key_from_local()
    if not key:
        raise SystemExit("GEMINI_API_KEY not found in the environment or .streamlit/secrets.toml")
    client = ai.GeminiClient(key, model=model or os.environ.get("GEMINI_MODEL", ai.DEFAULT_GEMINI_MODEL))
    bs = _bundles()
    rows = []
    for n in load_notes():
        b = bs[n.get("dataset", "fixture")]
        prompt = ai.build_prompt(n["note"], b)
        if ai.screen_note(ai.sanitize_note(n["note"])[0]):  # flagged notes are never sent to the model
            reply, g, _ = ai.extract(n["note"], b, mode="live", client=client)
            rows.append((n, reply, g, None, None))
            print(n["id"], "screened (not sent)")
            continue
        reply = client.generate(prompt, ai.JSON_SCHEMA)
        if reply.raw is None:
            print(n["id"], "ERROR", reply.error)
            rows.append((n, reply, ai.GuardResult("ABSTAINED", [reply.error or "no output"]), None, None))
        else:
            prop, perr = ai.parse_model_output(reply.raw)
            g = ai.guard(prop, n["note"], b, perr)
            rows.append((n, reply, g, prop, perr))
            print(n["id"], g.state, reply.latency_ms, "ms")
            if record:
                ai.record_reply(prompt, reply.raw, f"Google {client.model} (live API call, free tier)", "gemini", note=n["id"],
                                model_short=client.model, extra={"latency_ms": reply.latency_ms})
        time.sleep(spacing_s)
    out = score(rows, f"gemini-live-{client.model}")
    write(out, "gemini_live")
    return out


EXPLAIN_CASES = [("fixture", "PO-104", 4, None), ("fixture", "PO-104", 3, None), ("fixture", "PO-105", 7, None), ("sample", "PO-2002", None, 60),
                 ("sample", "PO-2011", 6, None), ("sample", "PO-2004", None, 48)]


def explain_eval() -> dict:
    from .explain import build_facts, explain
    from .pipeline import build_plan, fit_models
    from .scenario import POChange, apply_changes

    rows = []
    for ds, po, wk, qty in EXPLAIN_CASES:
        b = load_dir(DATASETS[ds])
        m = fit_models(b)
        base = build_plan(b, m)
        line = b.inbound.set_index("po_line_id").loc[po]
        old_w = C.future_week_index(line["eta_week"])
        scen = build_plan(apply_changes(b, [POChange(po_line_id=po, new_plan_week=wk, new_open_qty=qty)]), m)
        facts = build_facts(base.recs[line["sku"]], scen.recs[line["sku"]], po, old_w, wk or old_w,
                            int(line["open_qty"]) if qty else None, qty)
        r = explain(facts)
        rows.append({"case": f"{ds} {po} week={wk} qty={qty}", "used": r["used"], "errors": r["errors"], "text": r["text"]})
    summary = {"explanations_from_model_validated": f"{sum(r['used'] == 'model' for r in rows)}/{len(rows)}",
               "template_fallbacks": sum(r["used"] == "template" for r in rows)}
    (C.AI_DIR / "eval" / "results_explain.json").write_text(json.dumps({"summary": summary, "rows": rows}, indent=2), encoding="utf-8")
    return summary


if __name__ == "__main__":
    args = sys.argv[1:]
    cmd = args[0] if args else "run"
    if cmd == "export":
        export()
    elif cmd == "live":
        print(json.dumps(live(record="--record" in args)["summary"], indent=2))
    else:
        src = args[args.index("--source") + 1] if "--source" in args else "claude"
        print(json.dumps(run(src)["summary"], indent=2))
        print(json.dumps(explain_eval(), indent=2))
