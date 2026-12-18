"""CSV ingestion and validation with actionable row-level errors.

Rules: nothing is silently filled. Blank cells are "missing", never zero. Errors block planning;
warnings are surfaced in the quality checks and drive manual-review flags.
CSV row numbers in messages are file line numbers (header = line 1).
"""
from __future__ import annotations

import hashlib
import io
import math
import re
from dataclasses import dataclass, field
from datetime import date
from pathlib import Path
from typing import Literal

import pandas as pd
from pydantic import BaseModel

from . import config as C

STATUSES = {"confirmed", "unconfirmed", "canceled", "received"}
INT_RE = re.compile(r"^-?\d+$")
FLOAT_RE = re.compile(r"^-?(\d+(\.\d*)?|\.\d+)$")
DATE_RE = re.compile(r"^\d{4}-\d{2}-\d{2}$")

SCHEMAS: dict[str, list[str]] = {
    "sku": ["sku", "product", "category", "lead_weeks", "safety_units", "case_pack", "unit_cost_usd"],
    "history": ["sku", "week", "demand_units", "units_sold", "promo_flag", "stockout_flag"],
    "stock": ["as_of", "sku", "on_hand", "reserved"],
    "inbound": ["po_line_id", "sku", "eta_week", "open_qty", "status"],
    "promotions": ["sku", "week", "planned_lift_pct"],
    "forecast": ["sku", "week", "forecast_units"],  # fixture only: fixed forecast input
}
REQUIRED_FILES = ["sku", "stock", "inbound", "promotions"]


class Issue(BaseModel):
    file: str
    row: int | None = None
    column: str | None = None
    code: str
    severity: Literal["error", "warning"]
    message: str


@dataclass
class DataBundle:
    name: str
    sku: pd.DataFrame
    stock: pd.DataFrame
    inbound: pd.DataFrame
    promotions: pd.DataFrame
    history: pd.DataFrame | None = None
    forecast_override: pd.DataFrame | None = None
    issues: list[Issue] = field(default_factory=list)
    signature: str = ""

    @property
    def ok(self) -> bool:
        return not any(i.severity == "error" for i in self.issues)

    @property
    def errors(self) -> list[Issue]:
        return [i for i in self.issues if i.severity == "error"]

    @property
    def warnings(self) -> list[Issue]:
        return [i for i in self.issues if i.severity == "warning"]

    def issues_frame(self) -> pd.DataFrame:
        cols = ["severity", "file", "row", "column", "code", "message"]
        return pd.DataFrame([i.model_dump() for i in self.issues], columns=cols) if self.issues else pd.DataFrame(columns=cols)


class _Ctx:
    def __init__(self, file: str):
        self.file = file
        self.issues: list[Issue] = []

    def err(self, code: str, msg: str, row: int | None = None, col: str | None = None) -> None:
        self.issues.append(Issue(file=self.file, row=row, column=col, code=code, severity="error", message=msg))

    def warn(self, code: str, msg: str, row: int | None = None, col: str | None = None) -> None:
        self.issues.append(Issue(file=self.file, row=row, column=col, code=code, severity="warning", message=msg))


def _line(idx: int) -> int:
    return int(idx) + 2


def _read_raw(content: bytes, ctx: _Ctx, name: str) -> pd.DataFrame | None:
    try:
        raw = pd.read_csv(io.BytesIO(content), dtype=str, keep_default_na=False, na_filter=False)
    except Exception as e:  # malformed CSV structure
        ctx.err("CSV_UNREADABLE", f"Could not parse {name}.csv as CSV: {e}. Save as UTF-8 comma-separated with a header row.")
        return None
    raw.columns = [str(c).strip().lstrip("\ufeff").lower() for c in raw.columns]
    if raw.columns.duplicated().any():
        ctx.err("DUPLICATE_COLUMNS", f"{name}.csv has duplicate column names: {sorted(set(raw.columns[raw.columns.duplicated()]))}")
        return None
    expected = SCHEMAS[name]
    missing = [c for c in expected if c not in raw.columns]
    extra = [c for c in raw.columns if c not in expected]
    if missing:
        ctx.err("MISSING_COLUMNS", f"{name}.csv is missing column(s) {missing}. Expected header: {','.join(expected)}")
        return None
    if extra:
        ctx.warn("EXTRA_COLUMNS", f"{name}.csv has unused column(s) {extra}; they are ignored.")
    out = raw[expected].copy()
    for c in expected:  # column-wise strip; safe for header-only files (DataFrame.apply drops columns when empty)
        out[c] = out[c].astype(str).str.strip()
    return out


def _int(raw: pd.DataFrame, col: str, ctx: _Ctx, *, nullable=False, lo: int | None = None, hi: int | None = None) -> pd.Series:
    out = pd.Series(pd.NA, index=raw.index, dtype="Int64")
    for idx, v in raw[col].items():
        if v == "":
            if not nullable:
                ctx.err("MISSING_VALUE", f"{col} is blank. Enter a whole number (use 0 for a true zero).", _line(idx), col)
            continue
        if not INT_RE.match(v):
            ctx.err("NOT_INTEGER", f"{col}='{v}' is not a whole number.", _line(idx), col)
            continue
        n = int(v)
        if lo is not None and n < lo or hi is not None and n > hi:
            rng = f"{lo}..{hi}" if hi is not None else f">= {lo}"
            ctx.err("OUT_OF_RANGE", f"{col}={n} must be {rng}.", _line(idx), col)
            continue
        out[idx] = n
    return out


def _float(raw: pd.DataFrame, col: str, ctx: _Ctx, *, lo: float | None = None, hi: float | None = None) -> pd.Series:
    out = pd.Series(float("nan"), index=raw.index, dtype="float64")
    for idx, v in raw[col].items():
        if v == "":
            ctx.err("MISSING_VALUE", f"{col} is blank.", _line(idx), col)
            continue
        if not FLOAT_RE.match(v):
            ctx.err("NOT_NUMBER", f"{col}='{v}' is not a finite number.", _line(idx), col)
            continue
        x = float(v)
        if not math.isfinite(x) or (lo is not None and x < lo) or (hi is not None and x > hi):
            ctx.err("OUT_OF_RANGE", f"{col}={v} must be between {lo} and {hi}.", _line(idx), col)
            continue
        out[idx] = x
    return out


def _monday(raw: pd.DataFrame, col: str, ctx: _Ctx) -> pd.Series:
    out = pd.Series([None] * len(raw), index=raw.index, dtype="object")
    for idx, v in raw[col].items():
        if not DATE_RE.match(v):
            ctx.err("BAD_DATE", f"{col}='{v}' must be an ISO date YYYY-MM-DD.", _line(idx), col)
            continue
        try:
            d = date.fromisoformat(v)
        except ValueError:
            ctx.err("BAD_DATE", f"{col}='{v}' is not a real calendar date.", _line(idx), col)
            continue
        if d.weekday() != 0:
            ctx.err("NOT_MONDAY", f"{col}={v} is a {d.strftime('%A')}; weeks are identified by their Monday start date.", _line(idx), col)
            continue
        out[idx] = d
    return out


def _flag(raw: pd.DataFrame, col: str, ctx: _Ctx) -> pd.Series:
    return _int(raw, col, ctx, lo=0, hi=1)


def _sku_ref(df: pd.DataFrame, known: set[str], ctx: _Ctx) -> None:
    for idx, s in df["sku"].items():
        if s == "":
            ctx.err("MISSING_VALUE", "sku is blank.", _line(idx), "sku")
        elif s not in known:
            ctx.err("UNKNOWN_SKU", f"sku '{s}' is not defined in sku.csv.", _line(idx), "sku")


def _dupes(df: pd.DataFrame, keys: list[str], ctx: _Ctx) -> None:
    dup = df[df.duplicated(keys, keep=False)]
    for idx, r in dup.iterrows():
        key = ", ".join(f"{k}={r[k]}" for k in keys)
        ctx.err("DUPLICATE_KEY", f"Duplicate key ({key}); each key must appear once.", _line(idx))


def _parse_sku(raw: pd.DataFrame, ctx: _Ctx) -> pd.DataFrame:
    df = pd.DataFrame({"sku": raw["sku"], "product": raw["product"], "category": raw["category"]})
    for idx, s in raw["sku"].items():
        if s == "":
            ctx.err("MISSING_VALUE", "sku is blank.", _line(idx), "sku")
        if raw.at[idx, "product"] == "":
            ctx.err("MISSING_VALUE", "product is blank.", _line(idx), "product")
    df["lead_weeks"] = _int(raw, "lead_weeks", ctx, lo=1, hi=6)
    df["safety_units"] = _int(raw, "safety_units", ctx, lo=0)
    df["case_pack"] = _int(raw, "case_pack", ctx, lo=1)
    df["unit_cost_usd"] = _float(raw, "unit_cost_usd", ctx, lo=0, hi=1e7)
    _dupes(df, ["sku"], ctx)
    return df


def _parse_history(raw: pd.DataFrame, ctx: _Ctx, known: set[str]) -> pd.DataFrame:
    df = pd.DataFrame({"sku": raw["sku"]})
    _sku_ref(df, known, ctx)
    df["week"] = _monday(raw, "week", ctx)
    df["demand_units"] = _int(raw, "demand_units", ctx, nullable=True, lo=0)
    df["units_sold"] = _int(raw, "units_sold", ctx, lo=0)
    df["promo_flag"] = _flag(raw, "promo_flag", ctx)
    df["stockout_flag"] = _flag(raw, "stockout_flag", ctx)
    first = C.history_week_date(1)
    for idx, d in df["week"].items():
        if isinstance(d, date) and d >= C.PLANNING_DATE:
            ctx.err("FUTURE_IN_HISTORY", f"week={d} is on/after the planning date {C.PLANNING_DATE}; history holds observed weeks only.", _line(idx), "week")
        elif isinstance(d, date) and d < first:
            ctx.err("OUT_OF_WINDOW", f"week={d} is before the 104-week window start {first}.", _line(idx), "week")
    for idx, r in df.iterrows():
        if r["demand_units"] is not pd.NA and r["units_sold"] is not pd.NA and pd.notna(r["demand_units"]) and pd.notna(r["units_sold"]):
            if r["units_sold"] > r["demand_units"]:
                ctx.err("SOLD_GT_DEMAND", f"units_sold={r['units_sold']} exceeds demand_units={r['demand_units']}.", _line(idx))
            if r["stockout_flag"] == 0 and r["units_sold"] < r["demand_units"]:
                ctx.warn("UNFLAGGED_SHORTFALL", f"units_sold < demand_units but stockout_flag=0 for {r['sku']} {r['week']}.", _line(idx))
        if pd.isna(r["demand_units"]):
            ctx.warn("MISSING_DEMAND", f"demand_units blank for {r['sku']} week {r['week']}: treated as missing (not zero) and excluded.", _line(idx), "demand_units")
    _dupes(df, ["sku", "week"], ctx)
    return df


def _history_gaps(df: pd.DataFrame, ctx: _Ctx) -> None:
    for sku, g in df.dropna(subset=["week"]).groupby("sku"):
        weeks = sorted(set(g["week"]))
        idxs = [C.history_week_index(w) for w in weeks]
        expected = set(range(min(idxs), C.HISTORY_WEEKS + 1))
        missing = sorted(expected - set(idxs))
        if missing:
            ds = ", ".join(str(C.history_week_date(i)) for i in missing[:5])
            ctx.warn("MISSING_WEEKS", f"{sku}: {len(missing)} week row(s) absent between first record and {C.history_week_date(C.HISTORY_WEEKS)} ({ds}). Not filled; excluded from baselines.")


def _parse_stock(raw: pd.DataFrame, ctx: _Ctx, known: set[str]) -> pd.DataFrame:
    df = pd.DataFrame({"sku": raw["sku"]})
    _sku_ref(df, known, ctx)
    df["as_of"] = _monday(raw, "as_of", ctx)
    df["on_hand"] = _int(raw, "on_hand", ctx, lo=0)
    df["reserved"] = _int(raw, "reserved", ctx, lo=0)
    for idx, r in df.iterrows():
        if isinstance(r["as_of"], date) and r["as_of"] != C.PLANNING_DATE:
            ctx.err("STALE_SNAPSHOT", f"as_of={r['as_of']} must equal the planning date {C.PLANNING_DATE}.", _line(idx), "as_of")
        if pd.notna(r["on_hand"]) and pd.notna(r["reserved"]) and r["reserved"] > r["on_hand"]:
            ctx.err("RESERVED_GT_ON_HAND", f"reserved={r['reserved']} exceeds on_hand={r['on_hand']} for {r['sku']}.", _line(idx), "reserved")
    _dupes(df, ["sku"], ctx)
    return df


def _parse_inbound(raw: pd.DataFrame, ctx: _Ctx, known: set[str]) -> pd.DataFrame:
    df = pd.DataFrame({"po_line_id": raw["po_line_id"], "sku": raw["sku"]})
    for idx, v in raw["po_line_id"].items():
        if v == "":
            ctx.err("MISSING_VALUE", "po_line_id is blank.", _line(idx), "po_line_id")
    _sku_ref(df, known, ctx)
    df["eta_week"] = _monday(raw, "eta_week", ctx)
    df["open_qty"] = _int(raw, "open_qty", ctx, lo=0)
    df["status"] = raw["status"].str.lower()
    for idx, s in df["status"].items():
        if s not in STATUSES:
            ctx.err("BAD_STATUS", f"status='{raw.at[idx, 'status']}' must be one of {sorted(STATUSES)}.", _line(idx), "status")
    for idx, r in df.iterrows():
        if r["status"] == "confirmed" and isinstance(r["eta_week"], date) and r["eta_week"] < C.PLANNING_DATE:
            ctx.warn("OVERDUE_PO", f"{r['po_line_id']} ({r['sku']}) is confirmed with ETA {r['eta_week']}, before the planning date. Flagged for review; arrival is NOT assumed.", _line(idx))
    _dupes(df, ["po_line_id"], ctx)
    return df


def _parse_promos(raw: pd.DataFrame, ctx: _Ctx, known: set[str]) -> pd.DataFrame:
    df = pd.DataFrame({"sku": raw["sku"]})
    _sku_ref(df, known, ctx)
    df["week"] = _monday(raw, "week", ctx)
    df["planned_lift_pct"] = _float(raw, "planned_lift_pct", ctx, lo=0, hi=300)
    _dupes(df, ["sku", "week"], ctx)
    return df


def _parse_forecast(raw: pd.DataFrame, ctx: _Ctx, known: set[str]) -> pd.DataFrame:
    df = pd.DataFrame({"sku": raw["sku"]})
    _sku_ref(df, known, ctx)
    df["week"] = _monday(raw, "week", ctx)
    df["forecast_units"] = _int(raw, "forecast_units", ctx, lo=0)
    _dupes(df, ["sku", "week"], ctx)
    return df


def _cross_checks(b: DataBundle, issues: list[Issue]) -> None:
    ctx = _Ctx("cross-file")
    skus = set(b.sku["sku"])
    stock_skus = set(b.stock["sku"])
    for s in sorted(skus - stock_skus):
        ctx.warn("MISSING_SNAPSHOT", f"{s} has no inventory snapshot in stock.csv: no projection or automatic order; manual review.")
    if b.history is not None:
        h = b.history.dropna(subset=["week"])
        promo_keys = {(r.sku, r.week) for r in b.promotions.itertuples() if isinstance(r.week, date) and r.week < C.PLANNING_DATE}
        flagged = {(r.sku, r.week) for r in h.itertuples() if isinstance(r.week, date) and pd.notna(r.promo_flag) and r.promo_flag == 1}
        for s, w in sorted(flagged - promo_keys):
            ctx.err("PROMO_LIFT_UNKNOWN", f"history has promo_flag=1 for {s} {w} but promotions.csv has no lift for that week; cannot normalize the historical lift.")
        for s, w in sorted(promo_keys - flagged):
            ctx.err("PROMO_FLAG_CONFLICT", f"promotions.csv lists a past promotion for {s} {w} but history promo_flag is not 1 for that week.")
        hist_skus = set(h["sku"])
        for s in sorted(skus - hist_skus):
            ctx.warn("NO_HISTORY", f"{s} has no history rows: manual review, no automatic order.")
    for r in b.promotions.itertuples():
        if isinstance(r.week, date) and r.week >= C.PLANNING_DATE and C.future_week_index(r.week) > C.HORIZON:
            ctx.warn("PROMO_BEYOND_HORIZON", f"Promotion for {r.sku} on {r.week} is beyond the {C.HORIZON}-week horizon; ignored.")
    if b.forecast_override is not None:
        f = b.forecast_override.dropna(subset=["week"])
        for s in sorted(skus):
            weeks = {C.future_week_index(w) for w in f.loc[f["sku"] == s, "week"]}
            if weeks != set(range(1, C.HORIZON + 1)):
                ctx.err("FORECAST_WEEKS", f"forecast.csv must hold weeks 1..{C.HORIZON} for {s}; found {sorted(weeks)}.")
    issues.extend(ctx.issues)


MAX_ISSUES_PER_CODE = 25


def _cap(issues: list[Issue]) -> list[Issue]:
    """Keep the first MAX_ISSUES_PER_CODE row-level issues per (file, code) and summarize the rest."""
    seen: dict[tuple[str, str], int] = {}
    out: list[Issue] = []
    for i in issues:
        k = (i.file, i.code)
        seen[k] = seen.get(k, 0) + 1
        if seen[k] <= MAX_ISSUES_PER_CODE:
            out.append(i)
    for (f, code), n in seen.items():
        if n > MAX_ISSUES_PER_CODE:
            sev = next(i.severity for i in issues if i.file == f and i.code == code)
            out.append(Issue(file=f, code=code, severity=sev, message=f"... and {n - MAX_ISSUES_PER_CODE} more {code} issue(s) in {f}."))
    return out


def load_from_bytes(files: dict[str, bytes], name: str) -> DataBundle:
    b = _load_from_bytes(files, name)
    b.issues = _cap(b.issues)
    return b


def _load_from_bytes(files: dict[str, bytes], name: str) -> DataBundle:
    """files: mapping of logical name ('sku','history',...) -> raw CSV bytes."""
    issues: list[Issue] = []
    sig = hashlib.sha256()
    for k in sorted(files):
        sig.update(k.encode())
        sig.update(files[k])
    missing_files = [f for f in REQUIRED_FILES if f not in files]
    if "history" not in files and "forecast" not in files:
        missing_files.append("history (or fixture forecast)")
    if missing_files:
        issues.append(Issue(file="dataset", code="MISSING_FILE", severity="error", message=f"Missing required file(s): {missing_files}"))
        empty = pd.DataFrame()
        return DataBundle(name, empty, empty, empty, empty, issues=issues, signature=sig.hexdigest())

    parsed: dict[str, pd.DataFrame | None] = {}
    raws: dict[str, pd.DataFrame | None] = {}
    for k in files:
        if k not in SCHEMAS:
            issues.append(Issue(file=k, code="UNKNOWN_FILE", severity="warning", message=f"{k}.csv is not used."))
            continue
        ctx = _Ctx(f"{k}.csv")
        raws[k] = _read_raw(files[k], ctx, k)
        issues.extend(ctx.issues)

    if raws.get("sku") is None:
        empty = pd.DataFrame()
        return DataBundle(name, empty, empty, empty, empty, issues=issues, signature=sig.hexdigest())
    ctx = _Ctx("sku.csv")
    parsed["sku"] = _parse_sku(raws["sku"], ctx)
    issues.extend(ctx.issues)
    known = set(parsed["sku"]["sku"]) - {""}

    parsers = {"history": _parse_history, "stock": _parse_stock, "inbound": _parse_inbound,
               "promotions": _parse_promos, "forecast": _parse_forecast}
    for k, fn in parsers.items():
        if raws.get(k) is None:
            parsed[k] = None
            continue
        ctx = _Ctx(f"{k}.csv")
        parsed[k] = fn(raws[k], ctx, known)
        if k == "history":
            _history_gaps(parsed[k], ctx)
        issues.extend(ctx.issues)

    if any(parsed.get(k) is None for k in REQUIRED_FILES):
        empty = pd.DataFrame()
        return DataBundle(name, parsed["sku"], empty, empty, empty, issues=issues, signature=sig.hexdigest())

    b = DataBundle(
        name=name, sku=parsed["sku"], stock=parsed["stock"], inbound=parsed["inbound"],
        promotions=parsed["promotions"], history=parsed.get("history"),
        forecast_override=parsed.get("forecast"), signature=sig.hexdigest(),
    )
    _cross_checks(b, issues)
    b.issues = issues
    return b


def load_dir(path: Path, name: str | None = None) -> DataBundle:
    path = Path(path)
    files = {p.stem: p.read_bytes() for p in sorted(path.glob("*.csv"))}
    return load_from_bytes(files, name or path.name)


def confirmed_receipts(inbound: pd.DataFrame) -> pd.DataFrame:
    """Confirmed, outstanding lines with ETA inside planning weeks 1..HORIZON, aggregated by SKU/week.

    Asserts that the aggregated total equals the eligible line total.
    """
    cols = ["sku", "plan_week", "receipt_units", "po_lines"]
    lines = inbound[(inbound["status"] == "confirmed")].copy()
    keep = [isinstance(d, date) and d >= C.PLANNING_DATE for d in lines["eta_week"]]
    lines = lines.loc[pd.Series(keep, index=lines.index, dtype=bool)]
    if lines.empty:
        return pd.DataFrame({"sku": pd.Series(dtype=str), "plan_week": pd.Series(dtype=int),
                             "receipt_units": pd.Series(dtype=int), "po_lines": pd.Series(dtype=str)})[cols]
    lines["plan_week"] = [C.future_week_index(d) for d in lines["eta_week"]]
    lines = lines[lines["plan_week"].between(1, C.HORIZON)]
    agg = (lines.groupby(["sku", "plan_week"], as_index=False)
           .agg(receipt_units=("open_qty", "sum"), po_lines=("po_line_id", lambda s: ", ".join(sorted(s)))))
    assert int(agg["receipt_units"].sum()) == int(lines["open_qty"].sum()), "receipt aggregation total mismatch"
    assert not agg.duplicated(["sku", "plan_week"]).any()
    return agg
