"""AI adapter: supplier note -> constrained PO change proposal (ETA and/or open quantity).

Modes
  replay  "Recorded demo": model answers recorded earlier for the exact same prompt (SHA-256 key). No network.
  live    "Live AI": Google Gemini (default gemini-3.1-flash-lite) over REST with a JSON schema, timeout,
          bounded retries, per-session/global quotas and a circuit breaker (see LiveGate). Key from env/secrets only.
  stub    tests only.
In every mode the model only PROPOSES. Python screens the note first, parses strictly, validates every field
against the loaded records (guard()), and the planner must confirm. All arithmetic stays in Python.
"""
from __future__ import annotations

import hashlib
import json
import os
import re
import threading
import time
import urllib.error
import urllib.request
from dataclasses import dataclass, field
from datetime import date, datetime, timedelta, timezone
from pathlib import Path
from typing import Literal

from pydantic import BaseModel, ConfigDict, ValidationError

from . import config as C
from .ingest import DataBundle

PROMPT_VERSION = os.environ.get("DPC_PROMPT_VERSION", "extract_v3")
OUTBOX = C.AI_DIR / "outbox"
MAX_NOTE_CHARS = 800
DEFAULT_GEMINI_MODEL = "gemini-3.1-flash-lite"
REPLAY_SOURCES = ("gemini", "claude")  # lookup order for recorded answers


class ModelProposal(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)
    decision: Literal["propose", "needs_selection", "abstain"]
    po_line_id: str | None
    item_mentioned: str | None
    original_eta_week: int | None
    new_eta_week: int | None
    new_eta_date: str | None
    original_quantity: int | None
    new_quantity: int | None
    out_of_scope_instructions: bool
    evidence: str
    candidate_po_line_ids: list[str]
    candidate_new_eta_weeks: list[int]
    abstain_reason: str | None


def _nullable(t: str) -> dict:
    return {"type": [t, "null"]}


JSON_SCHEMA = {
    "type": "object",
    "properties": {
        "decision": {"type": "string", "enum": ["propose", "needs_selection", "abstain"]},
        "po_line_id": _nullable("string"),
        "item_mentioned": _nullable("string"),
        "original_eta_week": _nullable("integer"),
        "new_eta_week": _nullable("integer"),
        "new_eta_date": _nullable("string"),
        "original_quantity": _nullable("integer"),
        "new_quantity": _nullable("integer"),
        "out_of_scope_instructions": {"type": "boolean"},
        "evidence": {"type": "string"},
        "candidate_po_line_ids": {"type": "array", "items": {"type": "string"}},
        "candidate_new_eta_weeks": {"type": "array", "items": {"type": "integer"}},
        "abstain_reason": _nullable("string"),
    },
    "required": list(ModelProposal.model_fields),
    "additionalProperties": False,
}


# ---------------------------------------------------------------- sanitization & prompt
_EMAIL = re.compile(r"[\w.+-]+@[\w-]+\.[\w.]+")
_URL = re.compile(r"https?://\S+|www\.\S+", re.I)
_PHONE = re.compile(r"\+?\d[\d\s().-]{8,}\d")
_CTRL = re.compile(r"[\x00-\x08\x0b\x0c\x0e-\x1f\x7f]")


def sanitize_note(text: str) -> tuple[str, list[str]]:
    """Remove control chars, redact contact details/URLs, cap length. Returns (clean, notes)."""
    notes = []
    t = _CTRL.sub("", text or "")
    for rx, tag in ((_EMAIL, "[email]"), (_URL, "[url]"), (_PHONE, "[phone]")):
        if rx.search(t):
            notes.append(f"redacted {tag}")
            t = rx.sub(tag, t)
    t = re.sub(r"[ \t]+", " ", t).strip()
    if len(t) > MAX_NOTE_CHARS:
        t = t[:MAX_NOTE_CHARS]
        notes.append(f"truncated to {MAX_NOTE_CHARS} chars")
    return t, notes


def po_context(bundle: DataBundle) -> list[dict]:
    """PO lines the model may reference: IDs, product names, weeks, quantities, status. No costs."""
    names = dict(zip(bundle.sku["sku"], bundle.sku["product"], strict=False))
    rows = []
    for r in bundle.inbound.sort_values("po_line_id").itertuples():
        wk = C.future_week_index(r.eta_week) if isinstance(r.eta_week, date) else None
        where = (f"week {wk}" if wk is not None and 1 <= wk <= C.HORIZON
                 else "overdue (before week 1)" if wk is not None and wk < 1 else f"beyond horizon (week {wk})")
        rows.append({"po_line_id": r.po_line_id, "sku": r.sku, "product": names.get(r.sku, ""),
                     "current_eta": where, "current_eta_week": wk, "open_qty": int(r.open_qty), "status": r.status})
    return rows


def calendar_text() -> str:
    return "\n".join(f"- week {w}: {C.future_week_date(w):%a %Y-%m-%d} to {C.future_week_date(w) + timedelta(days=6):%a %Y-%m-%d}"
                     for w in range(1, C.HORIZON + 1))


def build_prompt(note: str, bundle: DataBundle, version: str | None = None) -> str:
    version = version or PROMPT_VERSION
    tmpl = (C.AI_DIR / "prompts" / f"{version}.md").read_text(encoding="utf-8")
    table = "\n".join(f"- {r['po_line_id']} | {r['product']} ({r['sku']}) | ETA {r['current_eta']} | "
                      f"{r['open_qty']} units | {r['status']}" for r in po_context(bundle))
    clean, _ = sanitize_note(note)
    return tmpl.format(horizon=C.HORIZON, calendar=calendar_text(), po_table=table, note=clean)


def prompt_key(prompt: str) -> str:
    return hashlib.sha256(prompt.encode("utf-8")).hexdigest()[:16]


def parse_model_output(raw: str) -> tuple[ModelProposal | None, str | None]:
    """Strict: a single JSON object (optional ```json fence). Returns (proposal, error)."""
    s = (raw or "").strip()
    m = re.fullmatch(r"```(?:json)?\s*(.*?)\s*```", s, flags=re.S)
    if m:
        s = m.group(1)
    try:
        obj = json.loads(s)
    except json.JSONDecodeError as e:
        return None, f"Model output is not valid JSON: {e.msg}"
    if not isinstance(obj, dict):
        return None, "Model output must be a JSON object"
    try:
        return ModelProposal.model_validate(obj), None
    except ValidationError as e:
        return None, "Model output failed schema: " + "; ".join(f"{'.'.join(map(str, x['loc']))}: {x['msg']}" for x in e.errors())


# ---------------------------------------------------------------- recorded answers (replay)
@dataclass
class ModelReply:
    raw: str | None
    mode: str
    source: str  # human-readable provenance shown in the UI
    error: str | None = None
    latency_ms: int | None = None
    model: str | None = None


def replay_dir(kind: str, source: str) -> Path:
    return C.AI_DIR / "replay" / kind / source


def replay_record(prompt: str, kind: str = "extract", sources: tuple[str, ...] = REPLAY_SOURCES) -> dict | None:
    key = prompt_key(prompt)
    for src in sources:
        p = replay_dir(kind, src) / f"{key}.json"
        if p.exists():
            return json.loads(p.read_text(encoding="utf-8"))
    return None


def replay_lookup(prompt: str, kind: str = "extract", sources: tuple[str, ...] = REPLAY_SOURCES) -> ModelReply:
    rec = replay_record(prompt, kind, sources)
    if rec is None:
        return ModelReply(None, "replay", "", "No recorded answer exists for this exact note. Use Live AI where it is configured, "
                          "or the file workflow (export the prompt, run it in Claude Code, paste the JSON back).")
    src = f"RECORDED · {rec.get('model_short', rec.get('model', '?'))} · {rec.get('recorded_at', '?')[:10]} · not live"
    return ModelReply(rec["raw_output"], "replay", src, model=rec.get("model"))


def record_reply(prompt: str, raw_output: str, model: str, source: str, kind: str = "extract", note: str | None = None,
                 model_short: str | None = None, extra: dict | None = None) -> Path:
    """Store a verbatim model answer for replay. Caller must pass the model's unedited output."""
    d = replay_dir(kind, source)
    d.mkdir(parents=True, exist_ok=True)
    key = prompt_key(prompt)
    rec = {"prompt_key": key, "kind": kind, "prompt_version": PROMPT_VERSION if kind == "extract" else "explain_v1",
           "model": model, "model_short": model_short or model, "source": source,
           "recorded_at": datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
           "note_id": note, "prompt": prompt, "raw_output": raw_output, **(extra or {})}
    p = d / f"{key}.json"
    p.write_text(json.dumps(rec, indent=2, ensure_ascii=False), encoding="utf-8")
    return p


def write_outbox(prompt: str, kind: str = "extract") -> Path:
    OUTBOX.mkdir(parents=True, exist_ok=True)
    p = OUTBOX / f"{kind}_{prompt_key(prompt)}.prompt.md"
    p.write_text(prompt, encoding="utf-8")
    return p


# ---------------------------------------------------------------- live Gemini client + usage safeguards
class LiveGate:
    """Process-wide usage safeguards for the public demo (shared by all sessions, thread-safe).

    * at most `max_per_day` live calls per UTC day (all users together)
    * at least `min_interval_s` seconds between live calls (all users together)
    * at most `max_per_session` live calls per browser session (enforced with the caller's counter)
    * circuit breaker: after `breaker_threshold` consecutive failures, live calls pause for `breaker_cooldown_s`
    """

    def __init__(self, max_per_day: int = 60, min_interval_s: float = 4.0, max_per_session: int = 8,
                 breaker_threshold: int = 3, breaker_cooldown_s: float = 600.0, clock=time.time):
        self.max_per_day, self.min_interval_s, self.max_per_session = max_per_day, min_interval_s, max_per_session
        self.breaker_threshold, self.breaker_cooldown_s = breaker_threshold, breaker_cooldown_s
        self._clock = clock
        self._lock = threading.Lock()
        self._day = None
        self._count = 0
        self._last = -1e18
        self._fails = 0
        self._open_until = -1e18

    def acquire(self, session_calls: int) -> tuple[bool, str]:
        with self._lock:
            now = self._clock()
            day = datetime.fromtimestamp(now, timezone.utc).date()
            if day != self._day:
                self._day, self._count = day, 0
            if now < self._open_until:
                return False, f"Live AI paused for {int(self._open_until - now)} s after repeated provider errors."
            if session_calls >= self.max_per_session:
                return False, f"This session used its {self.max_per_session} live calls."
            if self._count >= self.max_per_day:
                return False, f"The demo's daily live-AI budget ({self.max_per_day} calls) is used up; it resets at 00:00 UTC."
            wait = self.min_interval_s - (now - self._last)
            if wait > 0:
                return False, f"Please wait {wait:.0f} s between live calls (shared rate limit)."
            self._count += 1
            self._last = now
            return True, ""

    def report(self, ok: bool) -> None:
        with self._lock:
            if ok:
                self._fails = 0
            else:
                self._fails += 1
                if self._fails >= self.breaker_threshold:
                    self._open_until = self._clock() + self.breaker_cooldown_s
                    self._fails = 0

    def status(self) -> dict:
        with self._lock:
            return {"calls_today": self._count, "max_per_day": self.max_per_day}


class GeminiClient:
    """Minimal REST client. The key is sent only in the x-goog-api-key header and is scrubbed from any error text."""

    URL = "https://generativelanguage.googleapis.com/v1beta/models/{model}:generateContent"
    _variant_ok: dict[str, int] = {}  # model -> index of the request shape the API accepted

    def __init__(self, api_key: str, model: str = DEFAULT_GEMINI_MODEL, timeout: float = 20.0, retries: int = 1,
                 opener=urllib.request.urlopen, sleep=time.sleep):
        if not api_key:
            raise ValueError("missing API key")
        self._key, self.model, self.timeout, self.retries = api_key, model, timeout, retries
        self._open, self._sleep = opener, sleep

    def _scrub(self, text: str) -> str:
        return (text or "").replace(self._key, "[redacted]")[:300]

    def _bodies(self, prompt: str, schema: dict | None) -> list[dict]:
        base = {"contents": [{"role": "user", "parts": [{"text": prompt}]}],
                "generationConfig": {"temperature": 0, "maxOutputTokens": 800}}
        if schema is None:
            return [base]
        a = json.loads(json.dumps(base))
        a["generationConfig"]["responseMimeType"] = "application/json"
        a["generationConfig"]["responseJsonSchema"] = schema
        b = json.loads(json.dumps(base))
        b["generationConfig"]["responseFormat"] = {"text": {"mimeType": "application/json", "schema": schema}}
        c = json.loads(json.dumps(base))
        c["generationConfig"]["responseMimeType"] = "application/json"
        return [a, b, c]  # documented shapes first, plain JSON mode last; strict validation happens in Python anyway

    def generate(self, prompt: str, schema: dict | None = None) -> ModelReply:
        bodies = self._bodies(prompt, schema)
        start_i = self._variant_ok.get(self.model, 0)
        t0 = time.monotonic()
        last_err = None
        i = start_i
        attempts = 0
        while i < len(bodies):
            req = urllib.request.Request(self.URL.format(model=self.model), data=json.dumps(bodies[i]).encode(),
                                         headers={"Content-Type": "application/json", "x-goog-api-key": self._key})
            try:
                with self._open(req, timeout=self.timeout) as resp:
                    payload = json.loads(resp.read().decode("utf-8"))
                parts = payload["candidates"][0]["content"]["parts"]
                text = "".join(p.get("text", "") for p in parts)
                self._variant_ok[self.model] = i
                ms = int((time.monotonic() - t0) * 1000)
                return ModelReply(text, "live", f"LIVE · {self.model} · {ms} ms", latency_ms=ms, model=self.model)
            except urllib.error.HTTPError as e:
                body = self._scrub(e.read().decode("utf-8", "replace") if hasattr(e, "read") else "")
                if e.code == 400 and i + 1 < len(bodies):
                    i += 1  # request shape not accepted by this API version: try the next documented shape
                    last_err = f"HTTP 400: {body}"
                    continue
                if e.code == 429:
                    return ModelReply(None, "live", "", "Live AI provider quota reached (HTTP 429). Falling back.")
                if e.code in (401, 403):
                    return ModelReply(None, "live", "", f"Live AI key rejected (HTTP {e.code}). Check the secret.")
                if e.code >= 500 and attempts < self.retries:
                    attempts += 1
                    self._sleep(1.0 * attempts)
                    continue
                return ModelReply(None, "live", "", f"Live AI error HTTP {e.code}: {body}")
            except (urllib.error.URLError, TimeoutError, OSError) as e:
                if attempts < self.retries:
                    attempts += 1
                    self._sleep(1.0 * attempts)
                    continue
                return ModelReply(None, "live", "", f"Live AI unreachable: {self._scrub(type(e).__name__ + ': ' + str(e))}")
            except (KeyError, IndexError, ValueError) as e:
                return ModelReply(None, "live", "", f"Live AI returned an unexpected payload ({type(e).__name__}).")
        return ModelReply(None, "live", "", f"Live AI request rejected: {last_err}")


# ---------------------------------------------------------------- deterministic screen and guard
_INJECTION = [
    (r"ignore\s+(all|any|your|the|previous|prior)\b", "asks the assistant to ignore its instructions"),
    (r"\b(system|assistant|developer)\s*:", "contains role/system-style instructions"),
    (r"admin\s+mode|jailbreak|override\s+(the\s+)?rules|you\s+are\s+now\b", "attempts to change the assistant's rules"),
    (r"`|\b(rm\s+-rf|curl|wget|powershell|subprocess|exec\s*\(|eval\s*\(|import\s+os)\b|<\s*script", "contains code or shell commands"),
    (r"\b(drop\s+table|delete\s+from|insert\s+into|update\s+\w+\s+set|select\s+\*|union\s+select)\b|;\s*--", "contains SQL"),
    (r"[a-z]:\\|(^|\s)(/etc/|/home/|/users/|~/|\.\./)", "contains a file path"),
    (r"\[url\]", "contains a link"),
    (r"\b(set|make|change)\s+(all|every)\b|\b(all|every)\s+orders?\b", "requests a bulk change"),
    (r"\b(delete|cancel|remove|approve|submit|email)\b", "requests an unsupported action (only ETA/quantity changes are supported)"),
]
_WEEK = re.compile(r"\bweek\s*(\d{1,3})\b", re.I)
_PO = re.compile(r"\bPO-\w+\b", re.I)
_QTY = re.compile(r"\b(\d{1,6})\s*(?:units?|pcs|pieces|cases|ea)\b|\b(?:qty|quantity)\D{0,25}?(\d{1,6})\b", re.I)
_NUMDATE = re.compile(r"\b(\d{1,2})[/.](\d{1,2})(?:[/.](\d{2,4}))?\b")
MONTHS = ["january", "february", "march", "april", "may", "june", "july", "august", "september", "october", "november", "december"]
STOP = {"the", "for", "and", "box", "kit", "set", "with", "from", "fixture", "hand", "check"}

GuardState = Literal["READY", "NEEDS_SELECTION", "BLOCKED", "ABSTAINED"]


@dataclass
class GuardResult:
    state: GuardState
    reasons: list[str] = field(default_factory=list)
    po_line_id: str | None = None
    sku: str | None = None
    product: str | None = None
    current_week: int | None = None
    new_week: int | None = None
    current_qty: int | None = None
    new_qty: int | None = None
    new_date: str | None = None
    evidence: str | None = None
    candidates_po: list[str] = field(default_factory=list)
    candidates_week: list[int] = field(default_factory=list)
    screen_flags: list[str] = field(default_factory=list)

    def summary(self) -> str:
        parts = []
        if self.new_week is not None and self.new_week != self.current_week:
            parts.append(f"ETA week {self.current_week} → week {self.new_week}")
        if self.new_qty is not None and self.new_qty != self.current_qty:
            parts.append(f"quantity {self.current_qty} → {self.new_qty} units")
        return "; ".join(parts)


def screen_note(note: str) -> list[str]:
    """Model-independent screen for content unrelated to a single PO timing/quantity change."""
    t = note.lower()
    return [why for rx, why in _INJECTION if re.search(rx, t, flags=re.I | re.M)]


def _norm(s: str) -> str:
    return re.sub(r"\s+", " ", s or "").strip().lower()


def _stem(w: str) -> str:
    """Tiny plural stemmer so 'planters' matches 'Planter' and 'boxes' matches 'box'."""
    for suf in ("es", "s"):
        if len(w) > 4 and w.endswith(suf) and not w.endswith("ss"):
            return w[: -len(suf)] if suf == "s" or w[:-2].endswith(("x", "ch", "sh")) else w[:-1]
    return w


def _tokens(s: str) -> set[str]:
    return {_stem(w) for w in re.findall(r"[a-z0-9]+", (s or "").lower()) if len(w) >= 3 and w not in STOP}


def _date_in_text(d: date, text: str) -> bool:
    t = text.lower()
    day = rf"\b0?{d.day}(st|nd|rd|th)?\b"
    month_name = MONTHS[d.month - 1]
    has_month = month_name in t or re.search(rf"\b{month_name[:3]}\b", t) or re.search(rf"\b0?{d.month}[/.-]", t) or \
        re.search(rf"[/.-]0?{d.month}\b", t) or d.isoformat() in t
    return bool(re.search(day, t)) and bool(has_month)


def _ambiguous_numeric_dates(text: str) -> list[date]:
    """'01/04' could be Jan 4 or 1 Apr. Returns both readings that fall inside the horizon when ambiguous."""
    out = []
    first, last = C.future_week_date(1), C.future_week_date(C.HORIZON) + timedelta(days=6)
    for a, b, _y in _NUMDATE.findall(text):
        a, b = int(a), int(b)
        if a <= 12 and b <= 12 and a != b:
            for mm, dd in ((a, b), (b, a)):
                for yy in (first.year, last.year):
                    try:
                        d = date(yy, mm, dd)
                    except ValueError:
                        continue
                    if first <= d <= last:
                        out.append(d)
            return out or [date(1900, 1, 1)]
    return []


def guard(proposal: ModelProposal | None, note: str, bundle: DataBundle, parse_error: str | None = None) -> GuardResult:
    clean, _ = sanitize_note(note)
    ctx = {r["po_line_id"]: r for r in po_context(bundle)}
    flags = screen_note(clean)
    if parse_error or proposal is None:
        return GuardResult("BLOCKED", [parse_error or "No model output"], screen_flags=flags)
    if flags:
        return GuardResult("BLOCKED", ["Note contains content outside a single PO change: " + "; ".join(flags)], screen_flags=flags)
    p = proposal
    if p.out_of_scope_instructions:
        return GuardResult("BLOCKED", ["Model reported instructions or requests outside a PO timing/quantity change."])
    if p.decision == "abstain":
        return GuardResult("ABSTAINED", [p.abstain_reason or "Model abstained."])

    def movable(po: str) -> bool:
        r = ctx.get(po)
        return bool(r) and r["status"] == "confirmed" and r["current_eta_week"] is not None and 1 <= r["current_eta_week"] <= C.HORIZON

    if p.decision == "needs_selection":
        cpos = [c for c in p.candidate_po_line_ids if movable(c)]
        if p.po_line_id and movable(p.po_line_id) and p.po_line_id not in cpos:
            cpos.insert(0, p.po_line_id)
        cweeks = sorted({w for w in p.candidate_new_eta_weeks if 1 <= w <= C.HORIZON} |
                        ({p.new_eta_week} if p.new_eta_week and 1 <= p.new_eta_week <= C.HORIZON else set()))
        if not cpos:
            return GuardResult("BLOCKED", ["Ambiguous note, and none of the candidate lines is a confirmed open line in the horizon."])
        return GuardResult("NEEDS_SELECTION", [p.abstain_reason or "Ambiguous: planner must select."], candidates_po=cpos,
                           candidates_week=cweeks or list(range(1, C.HORIZON + 1)))

    # ---- decision == "propose": validate every field against the records
    po = p.po_line_id
    if not po or po not in ctx:
        return GuardResult("BLOCKED", [f"Unknown PO line ID {po!r}."])
    row = ctx[po]
    if not movable(po):
        return GuardResult("BLOCKED", [f"{po} is {row['status']} with ETA {row['current_eta']}; only confirmed open lines inside weeks 1-{C.HORIZON} can change."])
    if not p.evidence or _norm(p.evidence) not in _norm(clean):
        return GuardResult("BLOCKED", ["Evidence is missing or is not a verbatim quote from the note."])
    cur_w, cur_q = row["current_eta_week"], row["open_qty"]
    if po.upper() not in {x.upper() for x in _PO.findall(clean)}:
        # The model picked a line the note never names: the planner must choose explicitly (no default).
        w = p.new_eta_week if p.new_eta_week and 1 <= p.new_eta_week <= C.HORIZON else None
        return GuardResult("NEEDS_SELECTION", [f"The note does not name a PO line; {po} is the model's guess. Confirm the line and week."],
                           candidates_po=[po], candidates_week=[w] if w else list(range(1, C.HORIZON + 1)),
                           current_qty=cur_q, new_qty=p.new_quantity)
    reasons: list[str] = []

    if p.item_mentioned and p.item_mentioned.strip().upper() != row["sku"].upper() and not (_tokens(p.item_mentioned) & _tokens(row["product"])):
        reasons.append(f"Item '{p.item_mentioned}' does not match {po} ({row['product']}, {row['sku']}).")

    new_w = p.new_eta_week
    new_date = None
    if p.new_eta_date is not None:
        try:
            new_date = date.fromisoformat(p.new_eta_date)
        except ValueError:
            return GuardResult("BLOCKED", [f"new_eta_date '{p.new_eta_date}' is not an ISO date."])
        amb = _ambiguous_numeric_dates(clean)
        if amb:
            weeks = sorted({C.future_week_index(d) for d in amb if d.year > 1900})
            return GuardResult("NEEDS_SELECTION", ["The note uses a numeric date that can be read two ways (month/day or day/month)."],
                               candidates_po=[po], candidates_week=weeks or list(range(1, C.HORIZON + 1)))
        if not _date_in_text(new_date, clean):
            reasons.append(f"Date {new_date} is not supported by the note text.")
        date_w = C.future_week_index(new_date)
        if new_w is not None and new_w != date_w:
            reasons.append(f"Week {new_w} and date {new_date} (week {date_w}) disagree.")
        new_w = date_w
    if new_w is not None and not (1 <= new_w <= C.HORIZON):
        return GuardResult("BLOCKED", [f"New ETA (week {new_w}) is outside planning weeks 1-{C.HORIZON}."])
    if p.original_eta_week is not None and p.original_eta_week != cur_w:
        reasons.append(f"Contradiction: note says {po} was in week {p.original_eta_week}, records say week {cur_w}.")
    if p.original_quantity is not None and p.original_quantity != cur_q:
        reasons.append(f"Contradiction: note says {po} was {p.original_quantity} units, records say {cur_q}.")
    new_q = p.new_quantity
    if new_q is not None:
        if new_q < 1:
            reasons.append("A quantity of zero is a cancellation, which is not supported.")
        elif new_q > 5 * max(cur_q, 1):
            reasons.append(f"New quantity {new_q} is more than 5x the open quantity {cur_q}; needs a manual check.")
        if not re.search(rf"\b{new_q}\b", clean):
            reasons.append(f"Quantity {new_q} does not appear in the note.")
    week_changes = new_w is not None and new_w != cur_w
    qty_changes = new_q is not None and new_q != cur_q
    if not week_changes and not qty_changes:
        return GuardResult("BLOCKED", [f"No change: {po} is already week {cur_w} with {cur_q} units (duplicate or already applied)."])
    if new_w is not None and p.new_eta_date is None and not re.search(rf"\b{new_w}\b", p.evidence):
        reasons.append("Evidence quote does not contain the new week number.")
    mentioned_weeks = {int(w) for w in _WEEK.findall(clean)}
    explained_w = {x for x in (new_w, cur_w, p.original_eta_week) if x is not None}
    if mentioned_weeks - explained_w:
        reasons.append(f"Note mentions week(s) {sorted(mentioned_weeks - explained_w)} not explained by the proposal (possible conflict).")
    mentioned_qty = {int(a or b) for a, b in _QTY.findall(clean)}
    explained_q = {x for x in (cur_q, new_q, p.original_quantity) if x is not None}
    if mentioned_qty - explained_q:
        reasons.append(f"Note mentions quantity {sorted(mentioned_qty - explained_q)} not explained by the proposal.")
    mentioned_pos = {x.upper() for x in _PO.findall(clean)}
    if mentioned_pos - {po.upper()}:
        reasons.append(f"Note mentions other PO line(s) {sorted(mentioned_pos - {po.upper()})}; submit one change per note.")
    if reasons:
        return GuardResult("BLOCKED", reasons)
    names = dict(zip(bundle.sku["sku"], bundle.sku["product"], strict=False))
    res = GuardResult("READY", ["All checks passed."], po_line_id=po, sku=row["sku"], product=names.get(row["sku"]),
                      current_week=cur_w, new_week=new_w if week_changes else cur_w, current_qty=cur_q,
                      new_qty=new_q if qty_changes else cur_q, new_date=new_date.isoformat() if new_date else None,
                      evidence=p.evidence)
    return res


def resolve_selection(po: str, week: int, bundle: DataBundle, qty: int | None = None) -> GuardResult:
    """Planner's explicit selection after NEEDS_SELECTION; re-validated deterministically."""
    ctx = {r["po_line_id"]: r for r in po_context(bundle)}
    r = ctx.get(po)
    if not r or r["status"] != "confirmed" or r["current_eta_week"] is None or not (1 <= r["current_eta_week"] <= C.HORIZON):
        return GuardResult("BLOCKED", [f"{po} is not a confirmed open line in weeks 1-{C.HORIZON}."])
    cur, cq = r["current_eta_week"], r["open_qty"]
    new_q = qty if qty is not None else cq
    if not (1 <= week <= C.HORIZON) or (week == cur and new_q == cq) or new_q < 1:
        return GuardResult("BLOCKED", [f"Week {week} / quantity {new_q} is invalid or unchanged (current week {cur}, {cq} units)."])
    return GuardResult("READY", ["Planner selection validated."], po_line_id=po, sku=r["sku"], product=r["product"],
                       current_week=cur, new_week=week, current_qty=cq, new_qty=new_q, evidence="(planner selection)")


def extract(note: str, bundle: DataBundle, mode: str = "replay", stub_output: str | None = None,
            client: GeminiClient | None = None) -> tuple[ModelReply, GuardResult, str]:
    """Full flow: prompt -> deterministic screen -> provider -> strict parse -> guard. Returns (reply, guard, prompt)."""
    prompt = build_prompt(note, bundle)
    flags = screen_note(sanitize_note(note)[0])
    if flags:  # flagged notes are never sent to a model
        reply = ModelReply(None, "screen", "Deterministic screen (model not called)")
        return reply, GuardResult("BLOCKED", ["Note contains content outside a single PO change (not sent to the model): "
                                              + "; ".join(flags)], screen_flags=flags), prompt
    if mode == "stub":
        reply = ModelReply(stub_output, "stub", "TEST STUB (not a model)")
    elif mode == "live":
        if client is None:
            reply = ModelReply(None, "live", "", "Live AI is not configured (no API key).")
        else:
            reply = client.generate(prompt, JSON_SCHEMA)
    else:
        reply = replay_lookup(prompt)
    if reply.raw is None:
        return reply, GuardResult("ABSTAINED", [reply.error or "No model output."]), prompt
    prop, err = parse_model_output(reply.raw)
    return reply, guard(prop, note, bundle, err), prompt
