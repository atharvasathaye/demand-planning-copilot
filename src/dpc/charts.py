"""Plotly charts. Labels sit outside the plotting area or in a dedicated row so they never overlap the lines."""
from __future__ import annotations

import pandas as pd
import plotly.graph_objects as go

from . import config as C
from .inventory import Recommendation

BLUE, ORANGE, GREEN, GREY, RED = "#2f5d8a", "#c25e00", "#2e7d32", "#5f6368", "#b3261e"


def balance_chart(base: Recommendation, scen: Recommendation | None, base_po: dict[int, str] | None = None,
                  scen_po: dict[int, str] | None = None) -> go.Figure:
    """Projected closing balance by week. base_po/scen_po map week -> PO label for the receipt row."""
    weeks = list(range(1, len(base.closes) + 1))
    x = [f"W{w}" for w in weeks]
    dates = [f"{C.future_week_date(w):%a %b %d}" for w in weeks]
    active = scen or base
    fig = go.Figure()
    arr = base.arrival_week
    fig.add_vrect(x0=arr - 1.5, x1=arr - 0.5, fillcolor="#e8eef6", opacity=0.6, line_width=0, layer="below")
    fig.add_trace(go.Scatter(x=x, y=base.closes, name="Baseline (no new order)" if scen else "Projected balance (no new order)",
                             mode="lines+markers", line=dict(color=BLUE, width=3), marker=dict(size=7),
                             customdata=dates, hovertemplate="%{x} · %{customdata}<br>%{y:,} units<extra>baseline</extra>"))
    if scen is not None:
        fig.add_trace(go.Scatter(x=x, y=scen.closes, name="After supplier change (no new order)", mode="lines+markers",
                                 line=dict(color=ORANGE, width=3), marker=dict(size=8, symbol="diamond"),
                                 hovertemplate="%{x}<br>%{y:,} units<extra>scenario</extra>"))
    if active.order_units > 0:
        fig.add_trace(go.Scatter(x=x, y=active.closes_with_order, name=f"With proposed order (+{active.order_units:,} in W{arr})",
                                 mode="lines", line=dict(color=ORANGE if scen else BLUE, width=2, dash="dot"),
                                 hovertemplate="%{x}<br>%{y:,} units<extra>with order</extra>"))
    lo = min(min(base.closes), min(active.closes), 0)
    hi = max(max(base.closes), max(active.closes_with_order), base.safety_units)
    pad = max(10, (hi - lo) * 0.12)
    fig.add_hline(y=0, line=dict(color=GREY, width=1.5))
    fig.add_hline(y=base.safety_units, line=dict(color=GREEN, width=1.5, dash="dash"))
    fig.add_annotation(xref="paper", x=1.005, y=base.safety_units, xanchor="left", showarrow=False,
                       text=f"Safety {base.safety_units:,}", font=dict(color=GREEN, size=12))
    fig.add_annotation(xref="paper", x=1.005, y=0, xanchor="left", yanchor="top", showarrow=False, text="Stockout",
                       font=dict(color=GREY, size=12))
    fig.add_annotation(x=x[arr - 1], yref="paper", y=0.01, yanchor="bottom", showarrow=False,
                       text="new order<br>lands", font=dict(size=11, color=BLUE))
    # Receipt row above the plot: one label per week, never on top of a line.
    labels: dict[int, list[str]] = {}
    for w, lab in (scen_po if scen is not None and scen_po is not None else (base_po or {})).items():
        labels.setdefault(w, []).append(lab)
    if scen is not None and base_po:
        for w, lab in base_po.items():
            if lab not in labels.get(w, []):
                labels.setdefault(w, []).append(f"<s>{lab}</s>")
    for w, labs in labels.items():
        fig.add_annotation(x=x[w - 1], yref="paper", y=1.0, yanchor="bottom", showarrow=False, align="center",
                           text="<br>".join(labs), font=dict(size=11, color=ORANGE if scen is not None else BLUE))
    fig.update_layout(height=380, margin=dict(l=8, r=78, t=48, b=10), font=dict(size=13, family="Inter, Segoe UI, sans-serif"),
                      yaxis=dict(title="Projected closing balance (units)", range=[lo - pad, hi + pad], gridcolor="#eceff3",
                                 zeroline=False, tickformat=","),
                      xaxis=dict(showgrid=False, tickangle=0, title=f"Week (W1 = week of {C.PLANNING_DATE:%b %d, %Y})"), plot_bgcolor="white", paper_bgcolor="white", hovermode="x unified",
                      legend=dict(orientation="h", yanchor="top", y=-0.25, x=0, font=dict(size=12)))
    return fig


def accuracy_chart(te: pd.DataFrame) -> go.Figure:
    t = te.dropna(subset=["sel_wape"]).sort_values("sel_wape")
    fig = go.Figure()
    fig.add_trace(go.Bar(y=t["sku"], x=t["sel_wape"] * 100, name="Selected method", orientation="h", marker_color=BLUE,
                         text=[f"{v:.0%}" for v in t["sel_wape"]], textposition="outside", cliponaxis=False, textfont=dict(size=12)))
    fig.add_trace(go.Bar(y=t["sku"], x=t["naive_wape"] * 100, name="Naive (last week)", orientation="h", marker_color="#b8c4d3"))
    fig.update_layout(barmode="group", height=420, margin=dict(l=8, r=30, t=10, b=8), plot_bgcolor="white",
                      xaxis=dict(title="WAPE on held-out weeks 89-104 (%, lower is better)", gridcolor="#eceff3"),
                      yaxis=dict(autorange="reversed"), legend=dict(orientation="h", y=-0.18), font=dict(size=13))
    return fig
