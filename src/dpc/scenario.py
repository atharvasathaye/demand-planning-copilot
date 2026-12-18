"""Scenario engine. Scenarios are lists of changes applied to COPIES of the source tables.
Source data is never modified. Undo = drop the last change; reset = empty list.
"""
from __future__ import annotations

import copy
from datetime import date
from typing import Literal

import pandas as pd
from pydantic import BaseModel, Field, model_validator

from . import config as C
from .ingest import DataBundle


class POChange(BaseModel):
    """Change one confirmed PO line: new ETA week and/or new open quantity (at least one)."""
    kind: Literal["po_change"] = "po_change"
    po_line_id: str
    new_plan_week: int | None = Field(default=None, ge=1, le=C.HORIZON)
    new_open_qty: int | None = Field(default=None, ge=1)
    origin: Literal["ai_confirmed", "manual", "test"] = "manual"
    evidence: str | None = None

    @model_validator(mode="after")
    def _something_changes(self):
        if self.new_plan_week is None and self.new_open_qty is None:
            raise ValueError("POChange needs a new week or a new quantity")
        return self

    def label(self) -> str:
        parts = []
        if self.new_plan_week is not None:
            parts.append(f"ETA → week {self.new_plan_week} ({C.future_week_date(self.new_plan_week):%b %d})")
        if self.new_open_qty is not None:
            parts.append(f"quantity → {self.new_open_qty}")
        return f"{self.po_line_id}: " + ", ".join(parts)


MovePO = POChange  # backward-compatible name used by earlier tests and docs


class PromoChange(BaseModel):
    kind: Literal["promo"] = "promo"
    sku: str
    plan_week: int = Field(ge=1, le=C.HORIZON)
    lift_pct: float = Field(ge=0, le=300)  # 0 removes a planned promotion
    origin: Literal["manual", "test"] = "manual"

    def label(self) -> str:
        return f"{self.sku} week {self.plan_week} planned lift = {self.lift_pct:g}%"


Change = POChange | PromoChange


class ScenarioError(ValueError):
    pass


def apply_changes(bundle: DataBundle, changes: list[Change]) -> DataBundle:
    b = copy.copy(bundle)
    b.inbound = bundle.inbound.copy(deep=True)
    b.promotions = bundle.promotions.copy(deep=True)
    for ch in changes:
        if isinstance(ch, POChange):
            m = b.inbound["po_line_id"] == ch.po_line_id
            if m.sum() != 1:
                raise ScenarioError(f"Unknown PO line {ch.po_line_id}")
            if b.inbound.loc[m, "status"].iloc[0] != "confirmed":
                raise ScenarioError(f"{ch.po_line_id} is not a confirmed open line")
            if ch.new_plan_week is not None:
                b.inbound.loc[m, "eta_week"] = C.future_week_date(ch.new_plan_week)
            if ch.new_open_qty is not None:
                b.inbound.loc[m, "open_qty"] = int(ch.new_open_qty)
        elif isinstance(ch, PromoChange):
            if b.forecast_override is not None:
                raise ScenarioError("Promotion scenarios need a history-based forecast; the fixture uses a fixed forecast input.")
            if ch.sku not in set(b.sku["sku"]):
                raise ScenarioError(f"Unknown SKU {ch.sku}")
            wk: date = C.future_week_date(ch.plan_week)
            p = b.promotions
            p = p[~((p["sku"] == ch.sku) & (p["week"] == wk))]
            if ch.lift_pct > 0:
                p = pd.concat([p, pd.DataFrame([{"sku": ch.sku, "week": wk, "planned_lift_pct": float(ch.lift_pct)}])], ignore_index=True)
            b.promotions = p.reset_index(drop=True)
    return b
