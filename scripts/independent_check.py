"""Independent re-implementation check (standard library + openpyxl only; does NOT import dpc).

Recomputes, from the raw CSVs, the model selection, the 8-week forecast, the projected balances and the
proposed orders, then compares them with an exported workbook.

Usage:
  python scripts/independent_check.py data/sample path/to/workbook.xlsx
  python scripts/independent_check.py data/sample --export      (exports a fresh workbook via the app code, then checks)

Note: written by the same author as the main code, but with a separate code path (no pandas, no shared functions),
so it catches implementation slips, not shared misunderstandings of the specification.
"""
from __future__ import annotations

import csv
import io
import math
import sys
from datetime import date, timedelta
from decimal import ROUND_HALF_UP, Decimal
from pathlib import Path

from openpyxl import load_workbook

PLAN = date(2026, 12, 14)
H, NHIST = 8, 104


def read(path: Path, name: str) -> list[dict]:
    with open(path / f"{name}.csv", newline="", encoding="utf-8-sig") as f:
        return list(csv.DictReader(f))


def hweek(i: int) -> date:
    return PLAN - timedelta(weeks=NHIST + 1 - i)


def half_up(x: float) -> int:
    return max(0, int(Decimal(repr(x)).quantize(Decimal(1), rounding=ROUND_HALF_UP)))


def forecast_one(method: str, base: list, origin: int, h: int) -> float | None:
    past = [v for v in base[: origin - 1] if v is not None]
    if method in ("ma4", "ma13"):
        k = 4 if method == "ma4" else 13
        return sum(past[-k:]) / k if len(past) >= k else None
    if method == "snaive52":
        src = origin + h - 1 - 52
        return base[src - 1] if 1 <= src <= origin - 1 else None
    if method == "naive_last":
        return past[-1] if past else None
    raise KeyError(method)


def main() -> int:
    data = Path(sys.argv[1])
    skus = read(data, "sku")
    hist = read(data, "history")
    stock = {r["sku"]: r for r in read(data, "stock")}
    inbound = read(data, "inbound")
    promos = {(r["sku"], r["week"]): float(r["planned_lift_pct"]) for r in read(data, "promotions")}

    idx = {hweek(i).isoformat(): i for i in range(1, NHIST + 1)}
    base = {s["sku"]: [None] * NHIST for s in skus}
    act = {s["sku"]: [None] * NHIST for s in skus}
    for r in hist:
        if r["demand_units"] == "":
            continue
        i = idx[r["week"]]
        d = float(r["demand_units"])
        lift = promos.get((r["sku"], r["week"]), 0.0) if r["promo_flag"] == "1" else 0.0
        base[r["sku"]][i - 1] = d / (1 + lift / 100)
        act[r["sku"]][i - 1] = d

    rank = {"ma4": 1, "ma13": 2, "snaive52": 3}
    selected, forecast = {}, {}
    for s in base:
        if sum(v is not None for v in base[s]) < 4:
            continue
        pairs = []
        for o in range(65, 82):
            for h in range(1, H + 1):
                t = o + h - 1
                a = act[s][t - 1]
                lift = promos.get((s, hweek(t).isoformat()), 0.0)
                fs = {}
                for m in rank:
                    b = forecast_one(m, base[s], o, h)
                    fs[m] = None if b is None else half_up(b * (1 + lift / 100))
                if a is not None and all(v is not None for v in fs.values()):
                    pairs.append((a, fs))
        scores = {}
        tot_a = sum(a for a, _ in pairs)
        for m in rank:
            if forecast_one(m, base[s], NHIST + 1, 1) is None or not pairs:
                continue
            err = sum(abs(fs[m] - a) for a, fs in pairs)
            scores[m] = err / tot_a if tot_a else err / len(pairs)
        best = min(scores, key=lambda m: (round(scores[m], 12), rank[m]))
        selected[s] = best
        forecast[s] = []
        for h in range(1, H + 1):
            wk = (PLAN + timedelta(weeks=h - 1)).isoformat()
            b = forecast_one(best, base[s], NHIST + 1, h)
            forecast[s].append(half_up(b * (1 + promos.get((s, wk), 0.0) / 100)))

    receipts = {}
    for r in inbound:
        if r["status"] != "confirmed":
            continue
        w = (date.fromisoformat(r["eta_week"]) - PLAN).days // 7 + 1
        if 1 <= w <= H:
            receipts.setdefault(r["sku"], [0] * H)[w - 1] += int(r["open_qty"])

    expect = {}
    for s in skus:
        k = s["sku"]
        if k not in forecast or k not in stock:
            expect[k] = {"order": 0, "closes": None}
            continue
        bal = int(stock[k]["on_hand"]) - int(stock[k]["reserved"])
        closes = []
        for w in range(H):
            bal += receipts.get(k, [0] * H)[w] - forecast[k][w]
            closes.append(bal)
        arr = int(s["lead_weeks"]) + 1
        need = max(0, int(s["safety_units"]) - closes[arr - 1])
        pack = int(s["case_pack"])
        order = math.ceil(need / pack) * pack if need else 0
        expect[k] = {"order": order, "closes": closes, "spend": round(order * float(s["unit_cost_usd"]), 2)}

    if len(sys.argv) > 2 and sys.argv[2] == "--export":
        sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))
        from dpc.exports import build_frames, to_xlsx  # only to produce the artefact under test
        from dpc.ingest import load_dir
        from dpc.pipeline import build_plan, fit_models
        b = load_dir(data)
        m = fit_models(b)
        wb_bytes = to_xlsx(build_frames(build_plan(b, m), m, "check", b.issues_frame(), []))
    else:
        wb_bytes = Path(sys.argv[2]).read_bytes()
    wb = load_workbook(io.BytesIO(wb_bytes), read_only=True)

    def rows(sheet):
        it = wb[sheet].iter_rows(values_only=True)
        hdr = next(it)
        return [dict(zip(hdr, r, strict=False)) for r in it]

    fails, checks = [], 0
    for r in rows("Forecast"):
        r = {"sku": r["SKU"], "plan_week": r["Week"], "forecast_units": r["Forecast (units)"], "method": r["Method"]}
        if r["forecast_units"] is None or r["sku"] not in forecast:
            continue
        checks += 1
        if int(r["forecast_units"]) != forecast[r["sku"]][int(r["plan_week"]) - 1]:
            fails.append(f"forecast {r['sku']} W{r['plan_week']}: workbook {r['forecast_units']} vs independent {forecast[r['sku']][int(r['plan_week']) - 1]}")
        if r["method"] != selected[r["sku"]]:
            fails.append(f"method {r['sku']}: workbook {r['method']} vs independent {selected[r['sku']]}")
    for r in rows("Inventory Projection"):
        r = {"sku": r["SKU"], "plan_week": r["Week"], "closing_balance": r["Closing stock (units)"]}
        checks += 1
        e = expect[r["sku"]]["closes"][int(r["plan_week"]) - 1]
        if int(r["closing_balance"]) != e:
            fails.append(f"close {r['sku']} W{r['plan_week']}: workbook {r['closing_balance']} vs independent {e}")
    for r in rows("Action Queue"):
        r = {"sku": r["SKU"], "order_units": r["Order qty (units)"], "order_spend_usd": r["Order value (USD)"]}
        checks += 2
        e = expect[r["sku"]]
        if int(r["order_units"]) != e["order"]:
            fails.append(f"order {r['sku']}: workbook {r['order_units']} vs independent {e['order']}")
        if e.get("spend") is not None and abs(float(r["order_spend_usd"]) - e["spend"]) > 0.005:
            fails.append(f"spend {r['sku']}: workbook {r['order_spend_usd']} vs independent {e['spend']}")
    print(f"Independent check: {checks - len(fails)}/{checks} values match")
    for f in fails[:20]:
        print("  MISMATCH", f)
    return 1 if fails else 0


if __name__ == "__main__":
    sys.exit(main())
