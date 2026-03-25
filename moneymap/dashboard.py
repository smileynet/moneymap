"""dashboard.py -- Interactive HTML budget dashboard.

Generates a single self-contained HTML file with interactive Plotly charts,
KPI summary cards, and data-driven insight annotations. Designed for families
reviewing their budget on any device -- phone, tablet, or laptop.

Design principles:
  - Every chart answers a specific question a family would ask
  - Insight annotations are computed from the data, not generic text
  - Mobile-first: touch targets, stacked layout, responsive charts
  - Navigation: sticky TOC on desktop, anchor links on mobile
  - Progressive disclosure: KPIs first, then charts, then methodology
"""

from __future__ import annotations

import html as html_mod
import math
from pathlib import Path
from typing import Any

import numpy as np
import pandas as pd
import plotly.graph_objects as go

from moneymap.config import MoneyMapConfig

# ---------------------------------------------------------------------------
# Theme
# ---------------------------------------------------------------------------

C = {
    "bg": "#0f1419", "surface": "#1a1f2e", "card": "#1e2538",
    "text": "#e8eef7", "muted": "#8899aa", "grid": "#2d3548",
    "green": "#22c55e", "red": "#ff4d6b", "blue": "#288cfa",
    "yellow": "#ffde73", "teal": "#3baa8f", "purple": "#7b68b8",
    "orange": "#e8923f", "pink": "#f472b6",
}

CAT_COLORS = [
    "#288cfa", "#ff4d6b", "#22c55e", "#ffde73", "#7b68b8",
    "#e8923f", "#3baa8f", "#f472b6", "#94a3b0", "#60a5fa",
    "#fb923c", "#a78bfa", "#34d399", "#fbbf24", "#f87171",
]

PLOTLY_LAYOUT = dict(
    paper_bgcolor=C["bg"], plot_bgcolor=C["surface"],
    font=dict(color=C["text"], family="Inter, system-ui, sans-serif", size=13),
    xaxis=dict(gridcolor=C["grid"], zerolinecolor=C["grid"]),
    yaxis=dict(gridcolor=C["grid"], zerolinecolor=C["grid"]),
    margin=dict(l=50, r=20, t=50, b=40),
    hoverlabel=dict(bgcolor=C["surface"], font_color=C["text"], font_size=13),
    dragmode=False,  # disable drag-to-zoom (confusing on mobile)
)

PLOTLY_CONFIG = dict(
    displayModeBar=False,  # hide toolbar (clutters mobile)
    responsive=True,
    scrollZoom=False,
)


def _theme(fig: go.Figure, height: int = 400) -> go.Figure:
    fig.update_layout(**PLOTLY_LAYOUT, height=height)
    return fig


def _esc(s: str) -> str:
    return html_mod.escape(str(s))


def _fmt(n: float) -> str:
    return f"${n:,.2f}"


def _pct(n: float, signed: bool = False) -> str:
    if n == 0:
        return "0.00%"
    sign = "+" if signed else ""
    return f"{n:{sign},.2f}%"


def _fmt_delta(n: float) -> str:
    sign = "+" if n >= 0 else "-"
    return f"{sign}${abs(n):,.2f}"


# ---------------------------------------------------------------------------
# Data helpers
# ---------------------------------------------------------------------------

def _budget_items(budget_df: pd.DataFrame) -> pd.DataFrame:
    """Extract item rows with numeric annual values."""
    df = budget_df[budget_df["row_type"] == "item"].copy()
    df["annual"] = pd.to_numeric(df["annual"], errors="coerce").fillna(0)
    df["monthly_avg"] = pd.to_numeric(df.get("monthly_avg", 0), errors="coerce").fillna(0)
    return df[df["annual"] > 0]


def _grand_total(budget_df: pd.DataFrame) -> float:
    gt = budget_df.loc[budget_df["row_type"] == "grand_total", "annual"]
    return float(pd.to_numeric(gt, errors="coerce").fillna(0).iloc[0]) if not gt.empty else 0


def _year_totals(monthly_df: pd.DataFrame) -> dict[str, float]:
    """Return {year: total_spending} from monthly pivot."""
    cols = sorted(c for c in monthly_df.columns if c.endswith("_total"))
    return {c.replace("_total", ""): float(monthly_df[c].sum()) for c in cols}


def _yoy_changes(monthly_df: pd.DataFrame) -> list[dict]:
    """Per-category YoY change between the two most recent full years."""
    cols = sorted(c for c in monthly_df.columns if c.endswith("_total"))
    if len(cols) < 2:
        return []
    prev_col, curr_col = cols[-2], cols[-1]
    prev_yr = prev_col.replace("_total", "")
    curr_yr = curr_col.replace("_total", "")
    changes = []
    for cat in monthly_df.index:
        prev = float(monthly_df.loc[cat, prev_col])
        curr = float(monthly_df.loc[cat, curr_col])
        delta = curr - prev
        pct = (delta / prev * 100) if prev > 0 else (100.0 if curr > 0 else 0)
        changes.append({"category": str(cat), "prev": prev, "curr": curr,
                         "delta": delta, "pct": pct, "prev_yr": prev_yr, "curr_yr": curr_yr})
    return sorted(changes, key=lambda x: -abs(x["delta"]))


# ---------------------------------------------------------------------------
# Charts
# ---------------------------------------------------------------------------

def _kpi_cards(config: MoneyMapConfig, budget_df: pd.DataFrame) -> str:
    spending = _grand_total(budget_df)
    surplus = config.income - spending
    rate = (surplus / config.income * 100) if config.income else 0

    def card(label, value, color, sub=""):
        sub_html = f'<div style="font-size:11px;color:{C["muted"]};margin-top:4px">{_esc(sub)}</div>' if sub else ""
        return f"""<div style="flex:1 1 140px;background:{C['card']};border-radius:12px;padding:20px 16px;
            text-align:center;border-top:3px solid {color}">
            <div style="font-size:11px;color:{C['muted']};text-transform:uppercase;letter-spacing:1.5px;
                margin-bottom:6px">{_esc(label)}</div>
            <div style="font-size:26px;font-weight:700;color:{color}">{_esc(value)}</div>
            {sub_html}</div>"""

    return f"""<div style="display:flex;gap:12px;flex-wrap:wrap;margin-bottom:28px">
        {card("Income", _fmt(config.income), C["green"], "Annual take-home")}
        {card("Spending", _fmt(spending), C["red"], f"{config.projection_year} projected")}
        {card("Surplus", _fmt(surplus), C["teal"] if surplus >= 0 else C["red"],
              "Deficit" if surplus < 0 else f"{rate:,.2f}% savings rate")}
        {card("Debts", _fmt(sum(d.balance for d in config.debts)) if config.debts else "$0",
              C["yellow"] if config.debts else C["teal"],
              f"{len(config.debts)} accounts" if config.debts else "Debt-free")}
    </div>"""


def _spending_donut(items: pd.DataFrame) -> go.Figure:
    """Where does the money go? Top 7 + Other."""
    top = items.nlargest(7, "annual")
    other = items[~items.index.isin(top.index)]["annual"].sum()
    labels = top["category"].tolist() + (["All other"] if other > 0 else [])
    values = top["annual"].tolist() + ([other] if other > 0 else [])
    colors = CAT_COLORS[:len(labels)]

    fig = go.Figure(go.Pie(
        labels=labels, values=values, hole=0.65,
        marker=dict(colors=colors, line=dict(color=C["bg"], width=2)),
        textinfo="label+percent", textposition="outside",
        textfont=dict(size=11),
        hovertemplate="<b>%{label}</b><br>%{value:$,.2f}/yr<br>%{percent:.2%}<extra></extra>",
        sort=False,
    ))
    total = sum(values)
    fig.update_layout(
        annotations=[dict(text=f"<b>{_fmt(total)}</b><br><span style='font-size:11px;color:{C['muted']}'>per year</span>",
                          x=0.5, y=0.5, font_size=22, showarrow=False, font=dict(color=C["text"]))],
        showlegend=False,
    )
    return _theme(fig, 420)


def _monthly_trend(monthly_df: pd.DataFrame) -> go.Figure:
    """How is spending changing month to month?"""
    month_cols = [c for c in monthly_df.columns if len(c) == 7 and "-" in c]
    if not month_cols:
        return _theme(go.Figure())
    totals = monthly_df[month_cols].sum()

    fig = go.Figure()
    # Shaded area for total
    fig.add_trace(go.Scatter(
        x=totals.index.tolist(), y=totals.values.tolist(),
        name="Total spending", mode="lines", fill="tozeroy",
        line=dict(color=C["blue"], width=2),
        fillcolor=f"rgba(40,140,250,0.12)",
        hovertemplate="<b>%{x}</b><br>Total: $%{y:,.2f}<extra></extra>",
    ))
    # Top 5 shown by default; use legend to focus if needed
    annual = monthly_df[month_cols].sum(axis=1)
    for i, cat in enumerate(annual.nlargest(5).index):
        vals = monthly_df.loc[cat, month_cols]
        fig.add_trace(go.Scatter(
            x=vals.index.tolist(), y=vals.values.tolist(),
            name=str(cat)[:25], mode="lines",
            line=dict(color=CAT_COLORS[i + 1], width=1.5, dash="dot"),
            hovertemplate=f"<b>{str(cat)[:25]}</b><br>%{{x}}: $%{{y:,.2f}}<extra></extra>",
        ))
    fig.update_layout(
        yaxis=dict(tickformat="$,.2f", title="Monthly spending"),
        legend=dict(orientation="h", yanchor="bottom", y=1.02, xanchor="left", x=0, font_size=11),
    )
    return _theme(fig, 380)


def _waterfall_yoy(monthly_df: pd.DataFrame) -> go.Figure | None:
    """Show ranked year-over-year deltas on a shared zero baseline."""
    changes = _yoy_changes(monthly_df)
    if not changes:
        return None

    prev_yr, curr_yr = changes[0]["prev_yr"], changes[0]["curr_yr"]
    net = round(sum(c["delta"] for c in changes), 2)
    movers = [c for c in changes if abs(c["delta"]) >= 100] or changes[:8]
    top_increases = sorted((c for c in movers if c["delta"] > 0), key=lambda c: c["delta"], reverse=True)[:6]
    top_decreases = sorted((c for c in movers if c["delta"] < 0), key=lambda c: c["delta"])[:2]
    selected = top_decreases + top_increases
    if not selected:
        return None

    labels = [c["category"][:24] for c in selected]
    values = [round(c["delta"], 2) for c in selected]
    colors = [C["green"] if value < 0 else C["orange"] for value in values]
    text = [_fmt_delta(value) for value in values]

    fig = go.Figure(go.Bar(
        y=labels,
        x=values,
        orientation="h",
        marker_color=colors,
        text=text,
        textposition="outside",
        textfont_size=11,
        hovertemplate="<b>%{y}</b><br>Change vs prior year: %{x:$+,.2f}<extra></extra>",
    ))
    fig.add_vline(x=0, line_width=1, line_color=C["muted"], opacity=0.8)
    fig.add_annotation(
        xref="paper", yref="paper", x=1, y=1.14, xanchor="right",
        text=f"Net change: {_fmt_delta(net)}",
        showarrow=False, font=dict(size=12, color=C["text"]),
        bgcolor=C["surface"], bordercolor=C["grid"], borderwidth=1, borderpad=6,
    )
    fig.update_layout(
        title=f"Actionable category creep: {prev_yr} → {curr_yr}",
        xaxis=dict(tickformat="$,.2f", title=f"Change in annual spending ({curr_yr} vs {prev_yr})"),
        yaxis=dict(autorange="reversed"),
        showlegend=False,
    )
    return _theme(fig, max(340, len(labels) * 42 + 120))


def _seasonal_heatmap(seasonal_df: pd.DataFrame) -> go.Figure | None:
    """When do we spend the most? Monthly heatmap by category."""
    if seasonal_df is None or seasonal_df.empty:
        return None
    months = ["Jan", "Feb", "Mar", "Apr", "May", "Jun",
              "Jul", "Aug", "Sep", "Oct", "Nov", "Dec"]
    month_cols = [m for m in months if m in seasonal_df.columns]
    if not month_cols:
        return None
    df = seasonal_df.copy()
    if "category" in df.columns:
        df = df.set_index("category")
    # Top 8 by amplitude
    df["amp"] = df[month_cols].max(axis=1) - df[month_cols].min(axis=1)
    df = df.nlargest(8, "amp")
    z = df[month_cols].values.tolist()
    cats = [str(c)[:22] for c in df.index]

    fig = go.Figure(go.Heatmap(
        z=z, x=month_cols, y=cats,
        colorscale=[[0, C["surface"]], [0.5, C["blue"]], [1, C["red"]]],
        hovertemplate="<b>%{y}</b><br>%{x}: %{z:.2f}x avg<extra></extra>",
        colorbar=dict(title="Index", tickformat=".2f"),
    ))
    fig.update_layout(yaxis=dict(autorange="reversed"))
    return _theme(fig, max(300, len(cats) * 40 + 80))


def _sankey(items: pd.DataFrame, config: MoneyMapConfig) -> go.Figure:
    """How does income flow to expenses and surplus?"""
    top = items.nlargest(8, "annual")
    other_total = items[~items.index.isin(top.index)]["annual"].sum()
    spending = items["annual"].sum()
    surplus = config.income - spending

    node_labels = ["Income"]
    node_colors = [C["green"]]
    links_s, links_t, links_v, links_c = [], [], [], []

    for i, (_, row) in enumerate(top.iterrows()):
        node_labels.append(str(row["category"])[:22])
        node_colors.append(CAT_COLORS[i])
        links_s.append(0); links_t.append(i + 1)
        links_v.append(float(row["annual"]))
        r, g, b = int(CAT_COLORS[i][1:3], 16), int(CAT_COLORS[i][3:5], 16), int(CAT_COLORS[i][5:7], 16)
        links_c.append(f"rgba({r},{g},{b},0.35)")

    if other_total > 0:
        idx = len(node_labels)
        node_labels.append("All other"); node_colors.append(C["muted"])
        links_s.append(0); links_t.append(idx); links_v.append(other_total)
        links_c.append(f"rgba(136,153,170,0.25)")

    idx = len(node_labels)
    if surplus >= 0:
        node_labels.append("Surplus"); node_colors.append(C["teal"])
    else:
        node_labels.append("Deficit"); node_colors.append(C["red"])
    links_s.append(0); links_t.append(idx); links_v.append(abs(surplus))
    links_c.append(f"rgba(59,170,143,0.3)" if surplus >= 0 else f"rgba(255,77,107,0.3)")

    fig = go.Figure(go.Sankey(
        node=dict(pad=12, thickness=18, label=node_labels, color=node_colors,
                  line=dict(width=0)),
        link=dict(source=links_s, target=links_t, value=links_v, color=links_c),
    ))
    return _theme(fig, 400)


def _scenario_range(budgets: dict, config: MoneyMapConfig) -> go.Figure | None:
    """Show planned spending plus headroom/overage relative to income."""
    if len(budgets) < 2:
        return None
    scenarios = []
    for name, df in budgets.items():
        gt = _grand_total(df)
        scenarios.append({"name": name.title(), "spending": gt, "surplus": config.income - gt})
    scenarios.sort(key=lambda s: s["spending"])

    labels = [s["name"] for s in scenarios]
    spending = [s["spending"] for s in scenarios]
    headroom = [max(config.income - value, 0) for value in spending]
    overage = [max(value - config.income, 0) for value in spending]

    fig = go.Figure()
    fig.add_trace(go.Bar(
        y=labels, x=spending, orientation="h", name="Planned spending",
        marker_color=C["blue"], text=[_fmt(v) for v in spending],
        textposition="inside", textfont=dict(color="white", size=14),
        hovertemplate="<b>%{y}</b><br>Planned spending: %{x:$,.2f}<extra></extra>",
    ))
    fig.add_trace(go.Bar(
        y=labels, x=headroom, base=spending, orientation="h", name="Headroom below income",
        marker_color=C["teal"], text=[_fmt(v) if v > 0 else "" for v in headroom],
        textposition="outside", textfont=dict(color=C["teal"], size=11),
        hovertemplate="<b>%{y}</b><br>Headroom: %{x:$,.2f}<extra></extra>",
    ))
    fig.add_trace(go.Bar(
        y=labels, x=overage, base=[config.income] * len(labels), orientation="h", name="Over income",
        marker_color=C["yellow"], text=[_fmt(v) if v > 0 else "" for v in overage],
        textposition="outside", textfont=dict(color=C["yellow"], size=11),
        hovertemplate="<b>%{y}</b><br>Over income: %{x:$,.2f}<extra></extra>",
    ))
    fig.add_trace(go.Scatter(
        y=labels, x=[config.income] * len(labels), mode="markers",
        marker=dict(symbol="line-ns", size=20, line_width=3, color=C["green"]),
        name=f"Income ({_fmt(config.income)})",
        hovertemplate="Income: %{x:$,.2f}<extra></extra>",
    ))
    for label, value, surplus in zip(labels, spending, [s["surplus"] for s in scenarios], strict=False):
        status = f"Surplus {_fmt(surplus)}" if surplus >= 0 else f"Deficit {_fmt(abs(surplus))}"
        status_color = C["teal"] if surplus >= 0 else C["yellow"]
        fig.add_annotation(
            x=value, y=label,
            xanchor="right" if surplus >= 0 else "left",
            xshift=-8 if surplus >= 0 else 8,
            text=status, showarrow=False,
            font=dict(size=11, color=status_color),
            bgcolor=C["surface"],
        )
    fig.update_layout(
        xaxis=dict(tickformat="$,.2f", title="Annual amount"),
        barmode="overlay", showlegend=True,
        legend=dict(orientation="h", yanchor="bottom", y=1.02),
    )
    return _theme(fig, 290)


def _subscriptions(subs_df: pd.DataFrame | None) -> go.Figure | None:
    """What are we paying for every month?"""
    if subs_df is None or subs_df.empty:
        return None
    cost_col = "annual_cost" if "annual_cost" in subs_df.columns else "annual_est"
    name_col = "service_name" if "service_name" in subs_df.columns else "merchant"
    if cost_col not in subs_df.columns or name_col not in subs_df.columns:
        return None
    df = subs_df.nlargest(12, cost_col)
    names = [str(n)[:28] for n in df[name_col]][::-1]
    costs = df[cost_col].tolist()[::-1]

    fig = go.Figure(go.Bar(
        y=names, x=costs, orientation="h",
        marker_color=C["blue"],
        text=[f"${v:,.2f}/yr" for v in costs], textposition="outside", textfont_size=11,
        hovertemplate="<b>%{y}</b><br>%{x:$,.2f}/yr<extra></extra>",
    ))
    total = df[cost_col].sum()
    fig.update_layout(xaxis=dict(tickformat="$,.2f"))
    return _theme(fig, max(300, len(names) * 32 + 80))


def _debt_payoff(config: MoneyMapConfig) -> go.Figure | None:
    """When will we be debt-free?"""
    if not config.debts:
        return None
    months_ahead = 36
    month_labels = [f"M{i}" for i in range(months_ahead + 1)]
    series: dict[str, list[float]] = {}
    payoff_months: dict[str, int | None] = {}

    for debt in config.debts:
        bals = [debt.balance]
        paid_off = None
        for m in range(1, months_ahead + 1):
            prev = bals[-1]
            if prev <= 0:
                bals.append(0)
                continue
            interest = prev * (debt.apr / 100 / 12)
            new = max(0, prev + interest - debt.payment)
            bals.append(round(new, 2))
            if new == 0 and paid_off is None:
                paid_off = m
        series[debt.name] = bals
        payoff_months[debt.name] = paid_off

    fig = go.Figure()
    for i, (name, bals) in enumerate(series.items()):
        po = payoff_months[name]
        fig.add_trace(go.Scatter(
            x=month_labels, y=bals, name=name[:20],
            fill="tozeroy" if i == 0 else "tonexty",
            line=dict(color=CAT_COLORS[i], width=1.5),
            hovertemplate=f"<b>{name[:20]}</b><br>Month %{{x}}: $%{{y:,.2f}}<extra></extra>",
        ))
        if po is not None:
            fig.add_annotation(x=f"M{po}", y=0, text=f"{name[:12]} paid off",
                               showarrow=True, arrowhead=2, arrowcolor=C["green"],
                               font=dict(size=10, color=C["green"]))

    fig.update_layout(
        yaxis=dict(tickformat="$,.2f", title="Balance"),
        xaxis_title="Months from now",
        legend=dict(orientation="h", yanchor="bottom", y=1.02, font_size=11),
    )
    return _theme(fig, 350)


# ---------------------------------------------------------------------------
# Insight generators (data-driven, not generic)
# ---------------------------------------------------------------------------

def _insight_spending(items: pd.DataFrame, config: MoneyMapConfig) -> str:
    top = items.nlargest(3, "annual")
    top_names = ", ".join(f"{r['category']} ({_fmt(r['annual'])})" for _, r in top.iterrows())
    spending = items["annual"].sum()
    pct = spending / config.income * 100 if config.income else 0
    return f"Top 3 categories account for {_fmt(top.iloc[:3]['annual'].sum())} " \
           f"({_pct(top.iloc[:3]['annual'].sum() / spending * 100)} of spending): {top_names}."


def _insight_trend(monthly_df: pd.DataFrame) -> str:
    yt = _year_totals(monthly_df)
    years = sorted(yt.keys())
    if len(years) < 2:
        return "Not enough history for trend analysis."
    prev, curr = years[-2], years[-1]
    delta = yt[curr] - yt[prev]
    pct = delta / yt[prev] * 100 if yt[prev] > 0 else 0
    direction = "up" if delta > 0 else "down"
    return f"Spending went {direction} {_fmt(abs(delta))} ({_pct(pct, signed=True)}) from {prev} to {curr}. " \
           f"All trend lines are shown by default; use the legend to focus on specific categories."


def _insight_waterfall(monthly_df: pd.DataFrame) -> str:
    changes = _yoy_changes(monthly_df)
    if not changes:
        return ""
    growers = [c for c in changes if c["delta"] > 100][:3]
    reducers = [c for c in changes if c["delta"] < -100][:2]
    if not growers:
        return "Spending was relatively stable across categories."
    parts = [f"{c['category']} ({_fmt_delta(c['delta'])})" for c in growers]
    insight = f"Each bar shows a year-over-year category delta on a shared zero baseline. Biggest increases: {', '.join(parts)}."
    if reducers:
        insight += " Offsets came from: " + ", ".join(f"{c['category']} ({_fmt_delta(c['delta'])})" for c in reducers) + "."
    return insight


def _insight_scenarios(budgets: dict, config: MoneyMapConfig) -> str:
    totals = {n: _grand_total(df) for n, df in budgets.items()}
    best = min(totals, key=totals.get)
    worst = max(totals, key=totals.get)
    gap = totals[worst] - totals[best]
    return f"The gap between {best} and {worst} scenarios is {_fmt(gap)}/yr. " \
           f"Blue shows planned spending, teal shows room below income, and yellow marks scenarios that run over income."


def _insight_debt(config: MoneyMapConfig) -> str:
    if not config.debts:
        return ""
    total = sum(d.balance for d in config.debts)
    highest = max(config.debts, key=lambda d: d.apr)
    monthly_interest = total * (highest.apr / 100 / 12)
    return f"Total debt: {_fmt(total)}. Highest rate: {highest.name} at {_pct(highest.apr)} APR " \
           f"(~{_fmt(monthly_interest)}/mo in interest alone). Pay this one first."


# ---------------------------------------------------------------------------
# HTML assembly
# ---------------------------------------------------------------------------

CSS = """
<style>
  :root { --bg: %(bg)s; --surface: %(surface)s; --card: %(card)s;
          --text: %(text)s; --muted: %(muted)s; --grid: %(grid)s;
          --blue: %(blue)s; --green: %(green)s; --red: %(red)s; }
  * { box-sizing: border-box; margin: 0; padding: 0; }
  html { scroll-behavior: smooth; }
  body { background: var(--bg); color: var(--text);
         font-family: Inter, system-ui, -apple-system, sans-serif;
         line-height: 1.6; margin: 0; }
  .wrap { max-width: 900px; margin: 0 auto; padding: 24px 16px; }
  h1 { font-size: clamp(20px, 5vw, 28px); font-weight: 700; margin-bottom: 4px; }
  .subtitle { font-size: 13px; color: var(--muted); margin-bottom: 20px; }
  h2 { font-size: 17px; font-weight: 600; margin-top: 36px; margin-bottom: 12px;
       padding-bottom: 6px; border-bottom: 1px solid var(--grid);
       scroll-margin-top: 60px; }
  .insight { background: var(--surface); border-left: 3px solid var(--blue);
             padding: 10px 14px; margin: 8px 0 12px; border-radius: 0 8px 8px 0;
             font-size: 13px; color: var(--muted); line-height: 1.5; }
  .section { margin-bottom: 32px; }
  nav.toc { position: sticky; top: 0; z-index: 100; background: var(--bg);
            border-bottom: 1px solid var(--grid); padding: 8px 0;
            margin: 0 -16px 20px; overflow-x: auto; white-space: nowrap; }
  nav.toc a { display: inline-block; padding: 6px 14px; font-size: 12px;
              color: var(--muted); text-decoration: none; border-radius: 16px;
              transition: all 0.2s; }
  nav.toc a:hover, nav.toc a:focus { color: var(--text); background: var(--surface); }
  .method { background: var(--surface); border-radius: 8px; padding: 16px;
            margin-top: 32px; font-size: 12px; color: var(--muted); }
  .method h3 { font-size: 14px; color: var(--text); margin-bottom: 8px; }
  .method p { margin-bottom: 6px; }
  @media (max-width: 600px) {
    .wrap { padding: 16px 10px; }
    h2 { font-size: 15px; }
  }
</style>
""" % C


def _section(id: str, title: str, chart: go.Figure | None, insight: str) -> str:
    if chart is None:
        return ""
    chart_html = chart.to_html(full_html=False, include_plotlyjs=False, config=PLOTLY_CONFIG)
    insight_html = f'<div class="insight">{_esc(insight)}</div>' if insight else ""
    return f'<div class="section" id="{_esc(id)}"><h2>{_esc(title)}</h2>{insight_html}{chart_html}</div>'


def generate_dashboard(
    budgets: dict[str, pd.DataFrame],
    monthly_df: pd.DataFrame | None,
    seasonal_df: pd.DataFrame | None,
    subs_df: pd.DataFrame | None,
    config: MoneyMapConfig,
    output_dir: Path | str,
) -> str:
    """Generate a single interactive HTML budget dashboard."""
    import datetime

    output_dir = Path(output_dir)
    output_dir.mkdir(parents=True, exist_ok=True)
    budget_df = budgets.get("expected", pd.DataFrame())
    items = _budget_items(budget_df)

    parts: list[str] = []

    # -- Header --
    parts.append(f"""
    <h1>{_esc(config.household)} Budget Dashboard</h1>
    <div class="subtitle">{config.projection_year} Projection &middot;
    {datetime.date.today().isoformat()} &middot; Tap charts for details</div>""")

    # -- Navigation --
    nav_items = [
        ("summary", "Summary"), ("breakdown", "Breakdown"), ("trends", "Trends"),
        ("changes", "Changes"), ("seasonal", "Seasonal"), ("flow", "Cash Flow"),
        ("scenarios", "Scenarios"), ("subs", "Subscriptions"), ("debt", "Debt"),
    ]
    nav_links = " ".join(f'<a href="#{id}">{label}</a>' for id, label in nav_items)
    parts.append(f'<nav class="toc">{nav_links}</nav>')

    # -- KPIs --
    parts.append(f'<div id="summary">{_kpi_cards(config, budget_df)}</div>')

    # -- Spending donut --
    if not items.empty:
        parts.append(_section("breakdown", "Where does the money go?",
                              _spending_donut(items), _insight_spending(items, config)))

    # -- Monthly trend --
    if monthly_df is not None and not monthly_df.empty:
        parts.append(_section("trends", "How is spending changing?",
                              _monthly_trend(monthly_df), _insight_trend(monthly_df)))

    # -- Waterfall (YoY drivers) --
    if monthly_df is not None and not monthly_df.empty:
        wf = _waterfall_yoy(monthly_df)
        if wf is not None:
            parts.append(_section("changes", "What drove the change?",
                                  wf, _insight_waterfall(monthly_df)))

    # -- Seasonal heatmap --
    if seasonal_df is not None and not seasonal_df.empty:
        hm = _seasonal_heatmap(seasonal_df)
        if hm is not None:
            parts.append(_section("seasonal", "When do we spend the most?",
                                  hm, "Heatmap: brighter = above-average spending for that month. "
                                  "Use this to plan for expensive months ahead."))

    # -- Cash flow Sankey --
    if not items.empty:
        parts.append(_section("flow", "Where does income go?",
                              _sankey(items, config),
                              "Income flows left to right through expense categories to surplus or deficit."))

    # -- Scenario range --
    if len(budgets) > 1:
        sr = _scenario_range(budgets, config)
        if sr is not None:
            parts.append(_section("scenarios", "What are the possible outcomes?",
                                  sr, _insight_scenarios(budgets, config)))

    # -- Subscriptions --
    sub_chart = _subscriptions(subs_df)
    if sub_chart is not None:
        total = subs_df[("annual_cost" if "annual_cost" in subs_df.columns else "annual_est")].sum()
        parts.append(_section("subs", f"Subscriptions ({_fmt(total)}/yr)",
                              sub_chart, "Every bar is money leaving your account automatically each month. "
                              "Review each one: is it worth it?"))

    # -- Debt payoff --
    dp = _debt_payoff(config)
    if dp is not None:
        parts.append(_section("debt", "When will we be debt-free?",
                              dp, _insight_debt(config)))

    # -- Methodology --
    parts.append(f"""
    <div class="method">
        <h3>How this was calculated</h3>
        <p><b>Fixed expenses</b> (mortgage, insurance) are projected at their known amounts.</p>
        <p><b>Variable expenses</b> use a weighted historical average adjusted for inflation and seasonal patterns,
        in three scenarios (conservative, expected, lean).</p>
        <p><b>Overrides</b> pin volatile categories (taxes, cash) to user-specified amounts.</p>
        <p style="margin-top:10px;font-size:11px">Generated by moneymap &middot; All data processed locally &middot; No cloud services</p>
    </div>""")

    # -- Assemble HTML --
    plotly_js = '<script src="https://cdn.plot.ly/plotly-2.35.2.min.js"></script>'
    out = f"""<!DOCTYPE html>
<html lang="en">
<head>
<meta charset="UTF-8">
<meta name="viewport" content="width=device-width, initial-scale=1.0, user-scalable=yes">
<meta http-equiv="Cache-Control" content="no-cache, no-store, must-revalidate">
<meta http-equiv="Pragma" content="no-cache">
<meta http-equiv="Expires" content="0">
<title>{_esc(config.household)} Budget Dashboard</title>
{plotly_js}
{CSS}
</head>
<body>
<div class="wrap">{''.join(parts)}</div>
</body>
</html>"""

    path = output_dir / "budget_dashboard.html"
    path.write_text(out, encoding="utf-8")
    return str(path)
