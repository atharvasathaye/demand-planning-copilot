"""Planning explanation bound to validated facts.

Python computes every number. The model may only write sentences that reference fact IDs as {F_...}
placeholders; we substitute the computed values. Any digit outside a placeholder, unknown fact ID,
mismatched fact_ids list, banned claim, or direction error rejects the text and the verified
template is shown instead.
"""
from __future__ import annotations

import json
import re
from dataclasses import dataclass

from . import config as C
from .inventory import Recommendation

EXPLAIN_VERSION = "explain_v1"
PLACEHOLDER = re.compile(r"\{(F_[A-Z0-9_]+)\}")
UP = re.compile(r"\b(increase[sd]?|higher|rise[sn]?|rising|more|larger|grows?|up)\b", re.I)
DOWN = re.compile(r"\b(decrease[sd]?|lower|fewer|drops?|dropped|smaller|reduce[sd]?|falls?|fell|down|less)\b", re.I)
BANNED = re.compile(r"\b(sav(e|ed|es|ings)|guarantee[sd]?|accuracy improvement|improved accuracy|roi|adopt(ed|ion))\b|%|\$", re.I)


@dataclass
class Fact:
    id: str
    value: str
    description: str
    direction: str | None = None  # "up" | "down" | "none" for delta facts


def _wk(w: int | None) -> str:
    return "none in horizon" if w is None else f"week {w} ({C.future_week_date(w):%b %d})"


def build_facts(base: Recommendation, scen: Recommendation, po: str, old_week: int, new_week: int,
                old_qty: int | None = None, new_qty: int | None = None) -> dict[str, Fact]:
    a = base.arrival_week
    d_order = scen.order_units - base.order_units
    d_close = scen.close_at_arrival - base.close_at_arrival
    sign = lambda x: "up" if x > 0 else "down" if x < 0 else "none"  # noqa: E731
    facts = [
        Fact("F_PO", po, "PO line moved"),
        Fact("F_PRODUCT", f"{scen.product} ({scen.sku})", "item"),
        Fact("F_OLD_ETA", _wk(old_week), "original ETA"),
        Fact("F_NEW_ETA", _wk(new_week), "new ETA (user-confirmed scenario)"),
        Fact("F_ARRIVAL", _wk(a), "week a regular order placed now arrives (lead time + 1)"),
        Fact("F_SAFETY", f"{scen.safety_units} units", "safety stock"),
        Fact("F_PACK", f"{scen.case_pack} units", "case pack"),
        Fact("F_CLOSE_BASE", f"{base.close_at_arrival} units", "baseline projected closing balance at arrival week"),
        Fact("F_CLOSE_SCEN", f"{scen.close_at_arrival} units", "scenario projected closing balance at arrival week"),
        Fact("F_CLOSE_DELTA", f"{d_close:+d} units", "change in closing balance at arrival week", sign(d_close)),
        Fact("F_ORDER_BASE", f"{base.order_units} units", "baseline proposed order"),
        Fact("F_ORDER_SCEN", f"{scen.order_units} units", "scenario proposed order"),
        Fact("F_ORDER_DELTA", f"{d_order:+d} units", "change in proposed order", sign(d_order)),
        Fact("F_SPEND_SCEN", f"USD {scen.order_spend_usd:,.2f}", "scenario order value at unit cost (not placed)"),
        Fact("F_ACTION_BASE", base.action, "baseline action"),
        Fact("F_ACTION_SCEN", scen.action, "scenario action"),
        Fact("F_STOCKOUT_SCEN", _wk(scen.first_stockout_week), "scenario first projected stockout week"),
        Fact("F_BREACH_SCEN", _wk(scen.first_safety_breach_week), "scenario first safety breach week"),
    ]
    if old_qty is not None and new_qty is not None and old_qty != new_qty:  # only present for quantity changes
        facts += [Fact("F_OLD_QTY", f"{old_qty} units", "original open quantity on the PO line"),
                  Fact("F_NEW_QTY", f"{new_qty} units", "new open quantity (user-confirmed scenario)", sign(new_qty - old_qty))]
    return {f.id: f for f in facts}


def template(facts: dict[str, Fact]) -> str:
    v = {k: f.value for k, f in facts.items()}
    change = {"up": "increases", "down": "decreases", "none": "does not change"}[facts["F_ORDER_DELTA"].direction]
    if "F_NEW_QTY" in v:
        first = (f"{v['F_PO']} for {v['F_PRODUCT']} changes from {v['F_OLD_QTY']} to {v['F_NEW_QTY']}"
                 + (f" and moves from {v['F_OLD_ETA']} to {v['F_NEW_ETA']}. " if v["F_OLD_ETA"] != v["F_NEW_ETA"] else f", still due {v['F_NEW_ETA']}. "))
    else:
        first = f"{v['F_PO']} for {v['F_PRODUCT']} moves from {v['F_OLD_ETA']} to {v['F_NEW_ETA']}. "
    return (first +
            f"A regular order placed now arrives in {v['F_ARRIVAL']}; the projected closing balance that week goes from "
            f"{v['F_CLOSE_BASE']} to {v['F_CLOSE_SCEN']} against safety stock of {v['F_SAFETY']}. "
            f"The proposed order {change}: {v['F_ORDER_BASE']} -> {v['F_ORDER_SCEN']} (case pack {v['F_PACK']}). "
            f"Action: {v['F_ACTION_BASE']} -> {v['F_ACTION_SCEN']}. Nothing has been ordered.")


def build_prompt(facts: dict[str, Fact]) -> str:
    table = "\n".join(f"- {f.id}: {f.description}" + (f" [direction: {f.direction}]" if f.direction else "")
                      for f in facts.values())
    return (C.AI_DIR / "prompts" / f"{EXPLAIN_VERSION}.md").read_text(encoding="utf-8").format(fact_table=table)


@dataclass
class ExplainCheck:
    ok: bool
    errors: list[str]
    rendered: str


def validate(raw: str, facts: dict[str, Fact]) -> ExplainCheck:
    errs: list[str] = []
    try:
        s = raw.strip()
        m = re.fullmatch(r"```(?:json)?\s*(.*?)\s*```", s, flags=re.S)
        obj = json.loads(m.group(1) if m else s)
        sents = obj["sentences"]
        assert isinstance(sents, list) and 1 <= len(sents) <= 4
    except Exception as e:
        return ExplainCheck(False, [f"Unparseable or wrong shape: {type(e).__name__}"], "")
    used_all: set[str] = set()
    out = []
    for i, sent in enumerate(sents, 1):
        text, ids = sent.get("text", ""), sent.get("fact_ids", [])
        used = PLACEHOLDER.findall(text)
        used_all |= set(used)
        unknown = [u for u in used if u not in facts] + [u for u in ids if u not in facts]
        if unknown:
            errs.append(f"S{i}: unknown fact id(s) {sorted(set(unknown))}")
        if set(ids) != set(used):
            errs.append(f"S{i}: fact_ids {sorted(ids)} do not match placeholders {sorted(set(used))}")
        bare = PLACEHOLDER.sub("", text)
        if re.search(r"\d", bare):
            errs.append(f"S{i}: contains a number not bound to a fact")
        if BANNED.search(bare):
            errs.append(f"S{i}: contains an unsupported claim or currency/percent text")
        if len(text) > 300:
            errs.append(f"S{i}: too long")
        # Direction check per clause, so "the balance falls, so the order rises" is judged clause by clause.
        raw_clauses = re.split(r"[,;:]|\bso\b|\bbecause\b|\bwhile\b|\bwhereas\b|\band\b", text, flags=re.I)
        for clause in raw_clauses:
            low = clause.lower()
            for topic, fid, ph in (("order", "F_ORDER_DELTA", "{F_ORDER"), ("balance", "F_CLOSE_DELTA", "{F_CLOSE")):
                if (topic in low or ph.lower() in low) and fid in facts:
                    d = facts[fid].direction
                    up, down = UP.search(PLACEHOLDER.sub("", clause)), DOWN.search(PLACEHOLDER.sub("", clause))
                    if (d == "up" and down) or (d == "down" and up) or (d == "none" and (up or down) and "not" not in low):
                        errs.append(f"S{i}: direction words contradict {fid} ({d})")
        out.append(PLACEHOLDER.sub(lambda m: facts[m.group(1)].value if m.group(1) in facts else "??", text))
    for req in ("F_ORDER_BASE", "F_ORDER_SCEN"):
        if req not in used_all:
            errs.append(f"missing required fact {req}")
    return ExplainCheck(not errs, errs, " ".join(out) if not errs else "")


def explain(facts: dict[str, Fact], mode: str = "replay", raw: str | None = None, live_fn=None) -> dict:
    """Return model text if it passes every check, else the verified template. Never mixes the two.

    live_fn(prompt) -> ModelReply is supplied by the UI for Live AI mode (it applies the usage safeguards)."""
    from . import ai  # local import avoids a cycle

    prompt = build_prompt(facts)
    if mode == "stub":
        reply = ai.ModelReply(raw, "stub", "TEST STUB (not a model)")
    elif mode == "live" and live_fn is not None:
        reply = live_fn(prompt)
        if reply.raw is None:  # fall back to a recording of the same (number-free) prompt, then to the template
            rec = ai.replay_lookup(prompt, kind="explain")
            reply = rec if rec.raw is not None else reply
    else:
        reply = ai.replay_lookup(prompt, kind="explain")
    result = {"prompt": prompt, "source": reply.source, "model_raw": reply.raw, "errors": [], "used": "template",
              "text": template(facts)}
    if reply.raw is None:
        result["errors"] = [reply.error or "no model output"]
        return result
    chk = validate(reply.raw, facts)
    if chk.ok:
        result.update(used="model", text=chk.rendered)
    else:
        result["errors"] = chk.errors
    return result
