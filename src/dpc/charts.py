"""Plotly charts. Encoding comes from theme.CHART (colour + dash + marker so series never rely on colour alone).
Annotations sit outside the plotting area (right margin, top receipt row) so they never overlap the lines."""
from __future__ import annotations

import pandas as pd
import plotly.graph_objects as go

from . import config as C
from . import theme as T
from .inventory import Recommendation


def _state(v: int, safety: int) -> str:
    return "projected backorder" if v < 0 else "below safety stock" if v < safety else "at or above safety stock"


def _line(fig, x, y, enc, dates, safety, name=None, width=2.6, size=7):
    text = [f"{abs(v):,} units {'backordered' if v < 0 else 'on hand'} · {_state(v, safety)}" for v in y]
    fig.add_trace(go.Scatter(
        x=x, y=y, name=name or enc["name"], mode="lines+markers",
        line=dict(color=enc["color"], width=width, dash=enc["dash"]), marker=dict(size=size, symbol=enc["symbol"], color=enc["color"]),
        customdata=list(zip(dates, text, strict=True)),
        hovertemplate="<b>%{x}</b> · week of %{customdata[0]}<br>%{customdata[1]}<extra>" + (name or enc["name"]) + "</extra>"))


def balance_chart(base: Recommendation, scen: Recommendation | None, base_po: dict[int, str] | None = None,
                  scen_po: dict[int, str] | None = None, height: int = 360) -> go.Figure:
    """Projected closing stock by week.

    Without a scenario: projected stock and, if an order is recommended, stock with that order.
    With a confirmed supplier change: original (grey dashed), revised (blue) and revised with the recommended order (teal).
    base_po/scen_po map week -> receipt label for the row above the plot.
    """
    weeks = list(range(1, len(base.closes) + 1))
    x = [f"W{w}" for w in weeks]
    dates = [f"{C.future_week_date(w):%b %d}" for w in weeks]
    active = scen or base
    safety = base.safety_units
    fig = go.Figure()
    arr = active.arrival_week

    lo = min(min(base.closes), min(active.closes), min(active.closes_with_order), 0)
    hi = max(max(base.closes), max(active.closes), max(active.closes_with_order), safety)
    pad = max(10, (hi - lo) * 0.1)
    y0, y1 = lo - pad, hi + pad
    if lo < 0:  # projected backorder region
        fig.add_hrect(y0=y0, y1=0, fillcolor=T.CHART["risk_fill"], line_width=0, layer="below")
    fig.add_vrect(x0=arr - 1.5, x1=arr - 0.5, fillcolor=T.CHART["arrival_fill"], line_width=0, layer="below")

    if scen is not None:
        _line(fig, x, base.closes, T.CHART["baseline"], dates, safety, width=2, size=6)
        _line(fig, x, scen.closes, T.CHART["revised"], dates, safety)
    else:
        _line(fig, x, base.closes, T.CHART["current"], dates, safety)
    if active.order_units > 0:
        k = max(arr - 2, 0)  # identical to the projection before the order arrives: draw from the week before arrival
        _line(fig, x[k:], active.closes_with_order[k:], T.CHART["with_order"], dates[k:], safety,
              name=f"With recommended order (+{active.order_units:,} u, arrives W{arr})", width=2.2, size=6)

    fig.add_hline(y=0, line=dict(color=T.CHART["zero"], width=1.2))
    fig.add_hline(y=safety, line=dict(color=T.CHART["safety"], width=1.5, dash="dot"))
    fig.add_annotation(xref="paper", x=1.01, y=safety, xanchor="left", yanchor="bottom", showarrow=False,
                       text=f"Safety stock<br><b>{safety:,}</b>", align="left", font=dict(color=T.WARNING, size=11))
    fig.add_annotation(xref="paper", x=1.01, y=0, xanchor="left", yanchor="top", showarrow=False,
                       text="Zero" + ("<br><span style='font-size:10px'>below =<br>backorders</span>" if lo < 0 else ""),
                       align="left", font=dict(color=T.CRITICAL, size=11))
    fig.add_annotation(x=x[arr - 1], yref="paper", y=0.0, yanchor="bottom", showarrow=False,
                       text="order<br>arrives", font=dict(size=10.5, color=T.TEAL))

    # Receipt row above the plot: one compact label per week; replaced receipts are struck through.
    labels: dict[int, list[str]] = {}
    for w, lab in (scen_po if scen is not None and scen_po is not None else (base_po or {})).items():
        labels.setdefault(w, []).append(lab)
    if scen is not None and base_po:
        for w, lab in base_po.items():
            if lab not in labels.get(w, []):
                labels.setdefault(w, []).append(f"<s>{lab}</s>")
    for w, labs in labels.items():
        fig.add_annotation(x=x[w - 1], yref="paper", y=1.0, yanchor="bottom", showarrow=False, align="center",
                           text="<br>".join(labs), font=dict(size=10.5, color=T.TEXT_2))
    rows = max((len(v) for v in labels.values()), default=0)
    fig.update_layout(
        height=height, margin=dict(l=4, r=78, t=22 + 26 * rows, b=16), font=dict(size=12.5, family=T.FONT, color=T.TEXT),
        yaxis=dict(title=dict(text="Projected stock (units)", font=dict(size=12, color=T.TEXT_3)), range=[y0, y1], gridcolor=T.GRID,
                   zeroline=False, tickformat=",", tickfont=dict(color=T.TEXT_3)),
        xaxis=dict(showgrid=False, tickangle=0, tickfont=dict(color=T.TEXT_3),
                   tickvals=x, ticktext=[f"W{w}<br><span style='font-size:10px'>{d}</span>" for w, d in zip(weeks, dates, strict=True)]),
        plot_bgcolor=T.SURFACE, paper_bgcolor=T.SURFACE, hovermode="closest",
        hoverlabel=dict(bgcolor=T.SURFACE, bordercolor=T.BORDER, font=dict(size=12.5, family=T.FONT, color=T.TEXT)),
        legend=dict(orientation="h", yanchor="top", y=-0.2, x=0, font=dict(size=11.5), itemclick=False, itemdoubleclick=False),
    )
    return fig


def accuracy_chart(te: pd.DataFrame) -> go.Figure:
    """WAPE by SKU: selected method vs naive. SKUs where naive wins are labelled in the axis."""
    t = te.dropna(subset=["sel_wape"]).sort_values("sel_wape", ascending=False)
    worse = ~t["beats_naive"].astype(bool)
    ticks = [f"<b>{s} ▲</b>" if w else s for s, w in zip(t["sku"], worse, strict=True)]
    fig = go.Figure()
    fig.add_trace(go.Bar(y=ticks, x=t["naive_wape"] * 100, name="Naive (last week)", orientation="h", marker_color="#C9D2DE",
                         hovertemplate="%{y}: naive WAPE %{x:.0f}%<extra></extra>"))
    fig.add_trace(go.Bar(y=ticks, x=t["sel_wape"] * 100, name="Selected method", orientation="h", showlegend=False,
                         marker=dict(color=[T.WARNING if w else T.BLUE for w in worse]),
                         text=[f"{v:.0%}" for v in t["sel_wape"]], textposition="outside", cliponaxis=False, textfont=dict(size=11.5),
                         hovertemplate="%{y}: selected-method WAPE %{x:.0f}%<extra></extra>"))
    for name, colr in (("Selected method", T.BLUE), ("Selected, naive more accurate", T.WARNING)):  # legend keys only
        fig.add_trace(go.Bar(y=[None], x=[None], name=name, marker_color=colr, orientation="h"))
    fig.update_layout(barmode="group", height=max(300, 30 * len(t) + 70), margin=dict(l=4, r=36, t=8, b=4), plot_bgcolor=T.SURFACE,
                      paper_bgcolor=T.SURFACE, font=dict(size=12.5, family=T.FONT, color=T.TEXT), bargap=0.25,
                      xaxis=dict(title=dict(text="WAPE, held-out weeks (%, lower is better)", font=dict(size=12, color=T.TEXT_3)),
                                 gridcolor=T.GRID, ticksuffix="%"),
                      legend=dict(orientation="h", y=-0.16, x=0))
    return fig


def bias_chart(te: pd.DataFrame, cap: float = 40.0) -> go.Figure:
    """Bias by SKU: negative = under-forecast (stockout risk), positive = over-forecast (excess stock).
    Bars beyond +/-cap % are drawn to the edge and labelled with their true value so one outlier cannot flatten the rest."""
    t = te.dropna(subset=["sel_bias"]).sort_values("sel_bias")
    vals = t["sel_bias"] * 100
    shown = vals.clip(-cap, cap)
    col = [T.CRITICAL if b < 0 else T.TEAL for b in vals]
    text = [f"{b:+.0f}%" + (" (off scale)" if abs(b) > cap else "") for b in vals]
    fig = go.Figure(go.Bar(y=t["sku"], x=shown, orientation="h", marker_color=col, text=text, textposition="outside", cliponaxis=False,
                           textfont=dict(size=11.5), customdata=vals, hovertemplate="%{y}: bias %{customdata:+.1f}%<extra></extra>"))
    fig.add_vline(x=0, line=dict(color=T.TEXT_3, width=1))
    lim = min(cap, max(5.0, float(vals.abs().max()) * 1.1)) * 1.3
    fig.update_layout(height=max(300, 30 * len(t) + 70), margin=dict(l=4, r=44, t=8, b=4), plot_bgcolor=T.SURFACE, paper_bgcolor=T.SURFACE,
                      font=dict(size=12.5, family=T.FONT, color=T.TEXT), showlegend=False,
                      xaxis=dict(range=[-lim, lim], gridcolor=T.GRID, ticksuffix="%",
                                 title=dict(text="Negative = under-forecast · Positive = over-forecast", font=dict(size=12, color=T.TEXT_3))))
    return fig
