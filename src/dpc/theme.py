"""Design tokens for the UI and charts. One source of truth; .streamlit/config.toml mirrors the colour and type tokens.

Contrast ratios are checked in tests/test_theme.py (WCAG 2.2 AA: 4.5:1 for text, 3:1 for large text and graphics).
"""
from __future__ import annotations

# ---------------------------------------------------------------- colour
NAVY = "#13263D"        # header text, logo
BLUE = "#2459D3"        # primary actions, revised projection
TEAL = "#087F78"        # recommended replenishment
BG = "#F5F7FA"          # app background
SURFACE = "#FFFFFF"
TEXT = "#172B4D"
TEXT_2 = "#52647A"      # secondary text (6.0:1 on white, 5.6:1 on BG)
TEXT_3 = "#5E6E82"      # captions and axis labels (5.1:1 on white)
BORDER = "#DCE3EC"
GRID = "#EBEFF4"
SUCCESS = "#147D54"
WARNING = "#A65B00"
CRITICAL = "#BF3030"
NEUTRAL = "#7D899B"     # baseline / reference series (graphics only, 3.0:1 on white)

# Action status badges: (background, text). Text always carries the meaning; colour only reinforces it.
STATUS = {
    "EXPEDITE": ("#FBE9E9", "#A12828"),
    "ORDER": ("#FFF1DC", "#8A4B00"),
    "MANUAL REVIEW": ("#ECEFF4", "#3D4A5C"),
    "MONITOR": ("#E8EFFC", "#1E4FB8"),
    "HEALTHY": ("#E5F3EC", "#12704B"),
}
# Engine codes -> display labels (the engine keeps "OK"; planners read "HEALTHY").
DISPLAY_ACTION = {"OK": "HEALTHY"}

STATUS_DEFINITIONS = {
    "EXPEDITE": "Projected to run out before an order placed today can arrive (lead time + 1-week review). "
                "A regular order cannot prevent the gap: expedite or transfer stock. The order needed for later weeks is also shown.",
    "ORDER": "Projected stock in the arrival week of an order placed today is below safety stock. Order now; the quantity "
             "restores safety stock and is rounded up to the case pack.",
    "MANUAL REVIEW": "No automatic recommendation: the item has no stock snapshot for the planning date or no usable demand history.",
    "MONITOR": "No order is needed this week, but stock falls below safety stock later in the 8-week horizon. Next week's review "
               "handles it.",
    "HEALTHY": "Stays at or above safety stock for all 8 weeks with confirmed supply. No action.",
}

# Provenance chips used in the supplier workflow and audit trail
SOURCE = {
    "ai": ("#EEF2FB", "#2C3E86", "Extracted by AI"),
    "record": ("#EEF1F5", "#33445A", "From PO records"),
    "python": ("#E6F3F2", "#06625D", "Calculated in Python"),
    "human": ("#FFF1DC", "#7A4300", "Needs your approval"),
}

# ---------------------------------------------------------------- chart encoding (colour + dash + marker, never colour alone)
CHART = {
    "baseline": dict(color=NEUTRAL, dash="dash", symbol="circle-open", name="Original projection"),
    "current": dict(color=BLUE, dash="solid", symbol="circle", name="Projected stock (no new order)"),
    "revised": dict(color=BLUE, dash="solid", symbol="diamond", name="Revised after supplier change"),
    "with_order": dict(color=TEAL, dash="solid", symbol="square", name="With recommended order"),
    "safety": WARNING,
    "zero": CRITICAL,
    "risk_fill": "rgba(191,48,48,0.06)",
    "arrival_fill": "rgba(8,127,120,0.08)",
}
CATEGORICAL = [BLUE, TEAL, "#7A5AA6", WARNING, "#3E7CB1", NEUTRAL]

# ---------------------------------------------------------------- type, spacing, shape
FONT = "Inter, 'Segoe UI', system-ui, -apple-system, sans-serif"
TYPE = {"h1": 28, "h2": 20, "h3": 16, "kpi": 28, "body": 15, "table": 13.5, "label": 12.5}
SPACE = [0, 4, 8, 12, 16, 24, 32, 48]  # 8 px system with 4 px half-step
RADIUS = {"sm": 4, "md": 6, "lg": 8}
ICON = {"sm": 16, "md": 20, "lg": 24}
BREAKPOINTS = {"mobile": 640, "tablet": 1024, "desktop": 1366}


def action_label(code: str) -> str:
    return DISPLAY_ACTION.get(code, code)


def _lum(hex_color: str) -> float:
    r, g, b = (int(hex_color.lstrip("#")[i:i + 2], 16) / 255 for i in (0, 2, 4))
    lin = [c / 12.92 if c <= 0.03928 else ((c + 0.055) / 1.055) ** 2.4 for c in (r, g, b)]
    return 0.2126 * lin[0] + 0.7152 * lin[1] + 0.0722 * lin[2]


def contrast(fg: str, bg: str) -> float:
    a, b = sorted((_lum(fg), _lum(bg)), reverse=True)
    return (a + 0.05) / (b + 0.05)


LOGO_SVG = f"""<svg width="28" height="28" viewBox="0 0 28 28" xmlns="http://www.w3.org/2000/svg" role="img" aria-label="Demand Planning Copilot">
<rect x="1" y="1" width="26" height="26" rx="6" fill="{NAVY}"/>
<rect x="6" y="15" width="4" height="7" rx="1" fill="#8FB3F5"/><rect x="12" y="12" width="4" height="10" rx="1" fill="#8FB3F5"/>
<rect x="18" y="9" width="4" height="13" rx="1" fill="#8FB3F5"/>
<path d="M5 12 L11 8.5 L16 10 L23 5" stroke="#3FD0C4" stroke-width="2" fill="none" stroke-linecap="round" stroke-linejoin="round"/>
<circle cx="23" cy="5" r="1.8" fill="#3FD0C4"/></svg>"""

# Minimal CSS: tabular figures, badge/chip/stepper components and spacing that the theme config cannot express.
# Selectors use stable data-testid attributes or our own classes, never generated class names.
CSS = f"""
<style>
[data-testid="stMetricValue"], [data-testid="stDataFrame"], .num, table.dpc {{font-variant-numeric: tabular-nums;}}
[data-testid="stMetricLabel"] p {{font-size:{TYPE['label']}px; color:{TEXT_2}; font-weight:500; letter-spacing:.01em;}}
[data-testid="stMetricLabel"], [data-testid="stMetricLabel"] div, [data-testid="stMetricLabel"] p {{white-space:normal; overflow:visible; text-overflow:clip;}}
[data-testid="stMetricDelta"] div {{white-space:normal;}}
.dpc-head {{display:flex; align-items:center; gap:12px;}}
.dpc-title {{font-size:20px; font-weight:650; color:{NAVY}; line-height:1.2;}}
.dpc-sub {{font-size:13px; color:{TEXT_2};}}
.dpc-meta {{display:flex; flex-wrap:wrap; gap:6px; margin:2px 0 4px 0;}}
.chip {{display:inline-flex; align-items:center; gap:4px; padding:2px 8px; border-radius:{RADIUS['sm']}px; font-size:12px;
        font-weight:500; border:1px solid {BORDER}; background:{SURFACE}; color:{TEXT_2}; white-space:nowrap;}}
.chip b {{color:{TEXT}; font-weight:600;}}
.chip.warn {{background:#FFF7EA; border-color:#F0D2A6; color:#7A4300;}}
.chip.scn {{background:#FFF1DC; border-color:#F0C98F; color:#7A4300;}}
.chip.live {{background:#E5F3EC; border-color:#A9D6BF; color:#12704B;}}
.badge {{display:inline-block; padding:1px 8px; border-radius:{RADIUS['sm']}px; font-size:11.5px; font-weight:650; letter-spacing:.03em;}}
.src {{display:inline-block; padding:1px 7px; border-radius:{RADIUS['sm']}px; font-size:11px; font-weight:600; white-space:nowrap;}}
.lead {{font-size:15px; color:{TEXT}; line-height:1.5; margin:0 0 4px 0;}}
.muted {{color:{TEXT_2}; font-size:13px;}}
.why {{font-size:14.5px; line-height:1.55; color:{TEXT}; padding:10px 14px; border-left:3px solid {BLUE}; background:#F3F6FC;
       border-radius:0 {RADIUS['md']}px {RADIUS['md']}px 0; margin:4px 0 8px 0;}}
.steps {{display:flex; flex-wrap:wrap; gap:4px; align-items:center; margin:4px 0 8px 0;}}
.step {{display:inline-flex; align-items:center; gap:6px; padding:4px 10px; border-radius:{RADIUS['md']}px; font-size:12.5px;
        border:1px solid {BORDER}; background:{SURFACE}; color:{TEXT_2};}}
.step .n {{display:inline-flex; width:18px; height:18px; border-radius:9px; align-items:center; justify-content:center; font-size:11px;
           font-weight:700; background:#E3E9F2; color:{TEXT_2};}}
.step.done {{color:{SUCCESS}; border-color:#A9D6BF; background:#F2FAF6;}} .step.done .n {{background:{SUCCESS}; color:#fff;}}
.step.now {{color:{BLUE}; border-color:{BLUE}; background:#F0F4FD; font-weight:600;}} .step.now .n {{background:{BLUE}; color:#fff;}}
.step.stop {{color:{CRITICAL}; border-color:#E8B4B4; background:#FDF3F3; font-weight:600;}} .step.stop .n {{background:{CRITICAL}; color:#fff;}}
.step.ask {{color:{WARNING}; border-color:#F0C98F; background:#FFF7EA; font-weight:600;}} .step.ask .n {{background:{WARNING}; color:#fff;}}
.arrow {{color:{NEUTRAL}; font-size:12px;}}
table.dpc {{width:100%; border-collapse:collapse; font-size:13.5px; margin:4px 0;}}
table.dpc th {{text-align:left; font-weight:600; color:{TEXT_2}; font-size:12px; border-bottom:1px solid {BORDER}; padding:6px 8px;}}
table.dpc td {{border-bottom:1px solid {GRID}; padding:7px 8px; vertical-align:top; color:{TEXT};}}
table.dpc td.r, table.dpc th.r {{text-align:right;}}
table.dpc tr.chg td {{background:#F7F9FD;}}
.impact {{display:grid; grid-template-columns:repeat(auto-fit, minmax(170px, 1fr)); gap:8px; margin:6px 0 8px 0;}}
.imp {{border:1px solid {BORDER}; border-radius:{RADIUS['lg']}px; padding:10px 12px; background:{SURFACE};}}
.imp .k {{font-size:12px; color:{TEXT_2}; font-weight:500;}}
.imp .v {{font-size:22px; font-weight:650; color:{TEXT}; font-variant-numeric:tabular-nums; line-height:1.3;}}
.imp .v .was {{color:{NEUTRAL}; font-weight:500; font-size:16px; margin-right:6px;}}
.imp .d {{font-size:12.5px; color:{TEXT_2}; font-variant-numeric:tabular-nums;}}
.imp.chg {{border-color:{BLUE}; box-shadow: inset 3px 0 0 {BLUE};}}
.trail {{border-left:2px solid {BORDER}; margin-left:8px; padding-left:16px;}}
.trail .t {{position:relative; margin:0 0 12px 0;}}
.trail .t:before {{content:""; position:absolute; left:-22px; top:5px; width:10px; height:10px; border-radius:5px; background:{BORDER};}}
.trail .t.ok:before {{background:{SUCCESS};}} .trail .t.ask:before {{background:{WARNING};}} .trail .t.stop:before {{background:{CRITICAL};}}
.trail .t .h {{font-size:12px; font-weight:650; color:{TEXT_2}; text-transform:uppercase; letter-spacing:.04em;}}
.trail .t .b {{font-size:14px; color:{TEXT};}}
.st-key-kpis {{flex-wrap:wrap;}}
.st-key-kpis > div {{flex:1 1 168px; min-width:168px;}}
.st-key-qfilters {{flex-wrap:wrap; row-gap:8px;}}
.st-key-kpis [data-testid="stMetricLabel"] {{min-height:32px;}}
[data-testid="stSidebar"] [data-testid="stRadio"] small {{color:#c6d5e6;}}
.st-key-guide {{background:linear-gradient(110deg,#e2f6f2,#f1f6ff);border-color:#bfdedb!important;}}
.eyebrow {{color:#056960;letter-spacing:.1em;font-size:11px;font-weight:700;margin-bottom:3px;}}
.decision {{margin:8px 0 2px; font-size:16px;}}
[data-testid="stMetric"] {{background:#fff;box-shadow:0 2px 3px #132b4708;}}
.st-key-kpis [data-testid="stMetric"] {{border-top:3px solid #4071cc;}}
.st-key-kpi1 [data-testid="stMetric"] {{border-top-color:#c57728;}}
.st-key-kpi2 [data-testid="stMetric"] {{border-top-color:#138276;}}
.st-key-kpi3 [data-testid="stMetric"] {{border-top-color:#758ba3;}}
.st-key-kpi4 [data-testid="stMetric"] {{border-top-color:#795cb1;}}
[data-testid="stSidebar"] [data-testid="stCaptionContainer"] p {{color:#c1d3e6;}}
[data-testid="stMain"] [data-testid="stExpander"] {{background:white;}}
@media(max-width:700px) {{
  .st-key-plan_header [data-testid="stHorizontalBlock"] {{gap:8px;}}
  .st-key-plan_header [data-testid="stColumn"]:nth-child(n+2) {{min-width:0!important;flex:1 1 44%!important;width:44%!important;}}
  .st-key-plan_header [data-testid="stColumn"]:first-child {{min-height:31px;}}
  .st-key-kpis [data-testid="stMetric"] > div {{padding:10px!important;}}
  .st-key-kpis [data-testid="stMetricLabel"] span:has([data-testid="stMetricIcon"]) {{display:none;}}
  .st-key-kpis [data-testid="stMetricLabel"] p {{font-size:12px;line-height:1.25;}}
  .st-key-kpis [data-testid="stMetricDelta"] p {{font-size:11px;}}
  .st-key-kpis > div:last-child [data-testid="stMetricLabel"] {{min-height:16px;}}
  .st-key-kpis [data-testid="stMetricValue"] {{font-size:23px;}}
  .st-key-guide .muted {{display:none;}}
  .dpc-sub,.steps .arrow {{display:none;}}
  .dpc-title {{font-size:18px;}}
  .steps {{gap:5px;}}
  .st-key-kpis > div {{min-width:0;flex:1 1 140px;}}
  .impact {{grid-template-columns:repeat(2,minmax(0,1fr));}}
  .imp .v {{font-size:18px;overflow-wrap:anywhere;}}
  table.dpc {{font-size:12px;table-layout:fixed;overflow-wrap:anywhere;}}
}}
@media (prefers-reduced-motion: reduce) {{ * {{transition:none !important; animation:none !important;}} }}
</style>
"""


def badge(code: str) -> str:
    label = action_label(code)
    bg, fg = STATUS.get(label, ("#EEF1F5", TEXT))
    return f'<span class="badge" style="background:{bg};color:{fg}">{label}</span>'


def src_chip(kind: str) -> str:
    bg, fg, label = SOURCE[kind]
    return f'<span class="src" style="background:{bg};color:{fg}">{label}</span>'
