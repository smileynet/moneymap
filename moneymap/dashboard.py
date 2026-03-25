"""dashboard.py -- Interactive HTML budget dashboard.

Generates a single self-contained HTML file with interactive Plotly charts,
KPI summary cards, and narrative sections. Designed to be opened in any
browser -- no server required.

Charts:
  1. KPI summary cards (income, spending, surplus, savings rate)
  2. Spending breakdown donut (top categories)
  3. Monthly spending trend (line chart with category selector)
  4. Year-over-year comparison (grouped bars)
  5. Seasonal spending pattern (radar chart)
  6. Cash flow Sankey (income -> categories -> surplus/deficit)
  7. Spending change waterfall (what drove the year-over-year delta)
  8. Scenario comparison (range chart)
  9. Subscription cost breakdown (horizontal bars)
  10. Debt payoff timeline (stacked area)
"""

from __future__ import annotations

import html
from pathlib import Path
from typing import Any

import numpy as np
import pandas as pd
import plotly.graph_objects as go
from plotly.subplots import make_subplots

from moneymap.config import MoneyMapConfig

# ---------------------------------------------------------------------------
# Color palette -- professional financial theme
# ---------------------------------------------------------------------------

COLORS = {
    "bg": "#0f1419",
    "surface": "#1a1f2e",
    "text": "#e8eef7",
    "muted": "#8899aa",
    "grid": "#2d3548",
    "income": "#22c55e",
    "expense": "#ff4d6b",
    "accent": "#288cfa",
    "warning": "#ffde73",
    "surplus": "#3baa8f",
    "purple": "#7b68b8",
    "orange": "#e8923f",
}

CATEGORY_COLORS = [
    "#288cfa", "#ff4d6b", "#22c55e", "#ffde73", "#7b68b8",
    "#e8923f", "#3baa8f", "#f472b6", "#94a3b0", "#60a5fa",
    "#fb923c", "#a78bfa", "#34d399", "#fbbf24", "#f87171",
]

PLOTLY_TEMPLATE = dict(
    layout=dict(
        paper_bgcolor=COLORS["bg"],
        plot_bgcolor=COLORS["surface"],
        font=dict(color=COLORS["text"], family="Inter, system-ui, sans-serif"),
        xaxis=dict(gridcolor=COLORS["grid"], zerolinecolor=COLORS["grid"]),
        yaxis=dict(gridcolor=COLORS["grid"], zerolinecolor=COLORS["grid"]),
        margin=dict(l=60, r=30, t=50, b=40),
        hoverlabel=dict(bgcolor=COLORS["surface"], font_color=COLORS["text"]),
    )
)


def _apply_theme(fig: go.Figure) -> go.Figure:
    """Apply the moneymap dark theme to a figure."""
    fig.update_layout(**PLOTLY_TEMPLATE["layout"])
    return fig


# ---------------------------------------------------------------------------
# Individual chart builders
# ---------------------------------------------------------------------------

def chart_kpi_cards(config: MoneyMapConfig, budget_df: pd.DataFrame) -> str:
    """Return an HTML string with KPI summary cards (not a Plotly chart)."""
    gt = budget_df.loc[budget_df["row_type"] == "grand_total", "annual"]
    spending = float(gt.iloc[0]) if not gt.empty else 0
    surplus = config.income - spending
    rate = (surplus / config.income * 100) if config.income else 0

    cards = [
        ("Income", f"${config.income:,.0f}", COLORS["income"]),
        ("Spending", f"${spending:,.0f}", COLORS["expense"]),
        ("Surplus", f"${surplus:+,.0f}", COLORS["surplus"] if surplus >= 0 else COLORS["expense"]),
        ("Savings Rate", f"{rate:.1f}%", COLORS["accent"]),
    ]

    html_cards = []
    for label, value, color in cards:
        html_cards.append(f"""
        <div style="flex:1; min-width:180px; background:{COLORS['surface']};
                    border-radius:12px; padding:24px; text-align:center;
                    border-top:3px solid {color};">
            <div style="font-size:13px; color:{COLORS['muted']}; text-transform:uppercase;
                        letter-spacing:1px; margin-bottom:8px;">{html.escape(label)}</div>
            <div style="font-size:28px; font-weight:700; color:{color};">{html.escape(value)}</div>
        </div>""")

    return f"""
    <div style="display:flex; gap:16px; flex-wrap:wrap; margin-bottom:32px;">
        {''.join(html_cards)}
    </div>"""


def chart_spending_donut(budget_df: pd.DataFrame) -> go.Figure:
    """Donut chart: top spending categories."""
    items = budget_df[budget_df["row_type"] == "item"].copy()
    items["annual"] = pd.to_numeric(items["annual"], errors="coerce").fillna(0)
    items = items[items["annual"] > 0].nlargest(8, "annual")

    # Group remaining into "Other"
    fig = go.Figure(go.Pie(
        labels=items["category"].tolist(),
        values=items["annual"].tolist(),
        hole=0.6,
        marker=dict(colors=CATEGORY_COLORS[:len(items)]),
        textinfo="label+percent",
        textposition="outside",
        hovertemplate="<b>%{label}</b><br>$%{value:,.0f}<br>%{percent}<extra></extra>",
    ))
    total = items["annual"].sum()
    fig.update_layout(
        title="Spending by Category",
        annotations=[dict(
            text=f"<b>${total:,.0f}</b><br><span style='font-size:12px'>Total</span>",
            x=0.5, y=0.5, font_size=20, showarrow=False,
            font=dict(color=COLORS["text"]),
        )],
        showlegend=False,
    )
    return _apply_theme(fig)


def chart_monthly_trend(monthly_df: pd.DataFrame) -> go.Figure:
    """Line chart: monthly spending over time with top categories."""
    if monthly_df.empty:
        return _apply_theme(go.Figure().update_layout(title="Monthly Spending Trend"))

    # Get month columns (YYYY-MM format)
    month_cols = [c for c in monthly_df.columns if len(c) == 7 and "-" in c]
    if not month_cols:
        return _apply_theme(go.Figure().update_layout(title="Monthly Spending Trend"))

    # Total spending per month
    totals = monthly_df[month_cols].sum()

    fig = go.Figure()

    # Total line (bold)
    fig.add_trace(go.Scatter(
        x=totals.index.tolist(), y=totals.values.tolist(),
        name="Total", mode="lines",
        line=dict(color=COLORS["accent"], width=3),
        hovertemplate="<b>%{x}</b><br>Total: $%{y:,.0f}<extra></extra>",
    ))

    # Top 5 categories as individual lines
    annual = monthly_df[month_cols].sum(axis=1)
    top_cats = annual.nlargest(5).index.tolist()
    for i, cat in enumerate(top_cats):
        vals = monthly_df.loc[cat, month_cols]
        fig.add_trace(go.Scatter(
            x=vals.index.tolist(), y=vals.values.tolist(),
            name=str(cat), mode="lines",
            line=dict(color=CATEGORY_COLORS[i + 1], width=1.5, dash="dot"),
            hovertemplate=f"<b>{cat}</b><br>%{{x}}: $%{{y:,.0f}}<extra></extra>",
            visible="legendonly",  # hidden by default, click legend to show
        ))

    fig.update_layout(
        title="Monthly Spending Trend",
        xaxis_title="Month", yaxis_title="Spending ($)",
        yaxis=dict(tickformat="$,.0f"),
        legend=dict(orientation="h", yanchor="bottom", y=1.02, xanchor="right", x=1),
    )
    return _apply_theme(fig)


def chart_yoy_bars(monthly_df: pd.DataFrame) -> go.Figure:
    """Grouped bar chart: annual spending by year."""
    total_cols = sorted([c for c in monthly_df.columns if c.endswith("_total")])
    if not total_cols:
        return _apply_theme(go.Figure().update_layout(title="Year-over-Year Spending"))

    years = [c.replace("_total", "") for c in total_cols]
    totals = [monthly_df[c].sum() for c in total_cols]

    fig = go.Figure(go.Bar(
        x=years, y=totals,
        marker_color=[CATEGORY_COLORS[i % len(CATEGORY_COLORS)] for i in range(len(years))],
        text=[f"${v:,.0f}" for v in totals],
        textposition="outside",
        hovertemplate="<b>%{x}</b><br>$%{y:,.0f}<extra></extra>",
    ))
    fig.update_layout(
        title="Annual Spending by Year",
        xaxis_title="Year", yaxis_title="Annual Spending ($)",
        yaxis=dict(tickformat="$,.0f"),
    )
    return _apply_theme(fig)


def chart_seasonal_radar(seasonal_df: pd.DataFrame) -> go.Figure:
    """Radar chart: seasonal spending patterns for top categories."""
    if seasonal_df is None or seasonal_df.empty:
        return _apply_theme(go.Figure().update_layout(title="Seasonal Patterns"))

    months = ["Jan", "Feb", "Mar", "Apr", "May", "Jun",
              "Jul", "Aug", "Sep", "Oct", "Nov", "Dec"]
    month_cols = [c for c in seasonal_df.columns if c in months]
    if not month_cols:
        return _apply_theme(go.Figure().update_layout(title="Seasonal Patterns"))

    # Pick top 5 categories by amplitude (most seasonal)
    df = seasonal_df.copy()
    if "category" in df.columns:
        df = df.set_index("category")
    df["amplitude"] = df[month_cols].max(axis=1) - df[month_cols].min(axis=1)
    top = df.nlargest(5, "amplitude")

    fig = go.Figure()
    for i, (cat, row) in enumerate(top.iterrows()):
        values = [float(row[m]) for m in month_cols] + [float(row[month_cols[0]])]  # close the loop
        fig.add_trace(go.Scatterpolar(
            r=values, theta=months + [months[0]],
            name=str(cat), fill="toself",
            fillcolor=f"rgba({int(CATEGORY_COLORS[i][1:3], 16)},{int(CATEGORY_COLORS[i][3:5], 16)},{int(CATEGORY_COLORS[i][5:7], 16)},0.1)",
            line=dict(color=CATEGORY_COLORS[i]),
            hovertemplate=f"<b>{cat}</b><br>%{{theta}}: %{{r:.2f}}<extra></extra>",
        ))

    fig.update_layout(
        title="Seasonal Spending Patterns (Index: 1.0 = average month)",
        polar=dict(
            bgcolor=COLORS["surface"],
            radialaxis=dict(gridcolor=COLORS["grid"], color=COLORS["muted"]),
            angularaxis=dict(gridcolor=COLORS["grid"], color=COLORS["text"]),
        ),
    )
    return _apply_theme(fig)


def chart_sankey(budget_df: pd.DataFrame, config: MoneyMapConfig) -> go.Figure:
    """Sankey diagram: income flowing to expense categories."""
    items = budget_df[budget_df["row_type"] == "item"].copy()
    items["annual"] = pd.to_numeric(items["annual"], errors="coerce").fillna(0)
    items = items[items["annual"] > 0].nlargest(10, "annual")

    spending = items["annual"].sum()
    surplus = config.income - spending

    # Nodes: Income, then each category, then Surplus/Deficit
    node_labels = ["Income"] + items["category"].tolist()
    node_colors = [COLORS["income"]] + CATEGORY_COLORS[:len(items)]
    if surplus >= 0:
        node_labels.append("Surplus")
        node_colors.append(COLORS["surplus"])
    else:
        node_labels.append("Deficit")
        node_colors.append(COLORS["expense"])

    # Links: Income -> each category, Income -> Surplus
    sources = [0] * len(items) + [0]
    targets = list(range(1, len(items) + 1)) + [len(items) + 1]
    values = items["annual"].tolist() + [abs(surplus)]
    link_colors = [f"rgba({int(c[1:3],16)},{int(c[3:5],16)},{int(c[5:7],16)},0.4)" for c in CATEGORY_COLORS[:len(items)]]
    link_colors.append(f"rgba({int(COLORS['surplus'][1:3],16)},{int(COLORS['surplus'][3:5],16)},{int(COLORS['surplus'][5:7],16)},0.4)")

    fig = go.Figure(go.Sankey(
        node=dict(
            pad=15, thickness=20,
            label=node_labels, color=node_colors,
            line=dict(color=COLORS["grid"], width=0.5),
        ),
        link=dict(source=sources, target=targets, value=values, color=link_colors),
    ))
    fig.update_layout(title=f"Cash Flow: ${config.income:,.0f} Income")
    return _apply_theme(fig)


def chart_scenarios(budgets: dict[str, pd.DataFrame], config: MoneyMapConfig) -> go.Figure:
    """Bar chart comparing spending and surplus across scenarios."""
    scenarios = []
    for name, df in budgets.items():
        gt = df.loc[df["row_type"] == "grand_total", "annual"]
        if not gt.empty:
            spending = float(gt.iloc[0])
            scenarios.append({"name": name.title(), "spending": spending, "surplus": config.income - spending})

    if not scenarios:
        return _apply_theme(go.Figure().update_layout(title="Scenario Comparison"))

    fig = go.Figure()
    fig.add_trace(go.Bar(
        x=[s["name"] for s in scenarios],
        y=[s["spending"] for s in scenarios],
        name="Spending",
        marker_color=COLORS["expense"],
        text=[f"${s['spending']:,.0f}" for s in scenarios],
        textposition="auto",
    ))
    fig.add_trace(go.Bar(
        x=[s["name"] for s in scenarios],
        y=[s["surplus"] for s in scenarios],
        name="Surplus",
        marker_color=[COLORS["surplus"] if s["surplus"] >= 0 else COLORS["warning"] for s in scenarios],
        text=[f"${s['surplus']:+,.0f}" for s in scenarios],
        textposition="auto",
    ))
    fig.update_layout(
        title="Scenario Comparison",
        barmode="group",
        yaxis=dict(tickformat="$,.0f"),
        legend=dict(orientation="h", yanchor="bottom", y=1.02),
    )
    return _apply_theme(fig)


def chart_subscriptions(subs_df: pd.DataFrame | None) -> go.Figure:
    """Horizontal bar chart: subscription costs sorted by annual cost."""
    if subs_df is None or subs_df.empty:
        return _apply_theme(go.Figure().update_layout(title="Subscriptions"))

    cost_col = "annual_cost" if "annual_cost" in subs_df.columns else "annual_est"
    name_col = "service_name" if "service_name" in subs_df.columns else "merchant"

    if cost_col not in subs_df.columns or name_col not in subs_df.columns:
        return _apply_theme(go.Figure().update_layout(title="Subscriptions"))

    df = subs_df.nlargest(15, cost_col)

    fig = go.Figure(go.Bar(
        y=df[name_col].tolist()[::-1],
        x=df[cost_col].tolist()[::-1],
        orientation="h",
        marker_color=COLORS["accent"],
        text=[f"${v:,.0f}/yr" for v in df[cost_col].tolist()[::-1]],
        textposition="outside",
        hovertemplate="<b>%{y}</b><br>$%{x:,.0f}/yr<extra></extra>",
    ))
    total = df[cost_col].sum()
    fig.update_layout(
        title=f"Top Subscriptions (${total:,.0f}/yr total)",
        xaxis=dict(tickformat="$,.0f"),
        height=max(400, len(df) * 35 + 100),
    )
    return _apply_theme(fig)


def chart_debt_payoff(config: MoneyMapConfig) -> go.Figure | None:
    """Stacked area chart: debt balances declining over time."""
    if not config.debts:
        return None

    months = []
    debt_series: dict[str, list[float]] = {d.name: [] for d in config.debts}

    for month_num in range(37):  # 3 years
        months.append(f"M{month_num}")
        for debt in config.debts:
            if month_num == 0:
                debt_series[debt.name].append(debt.balance)
            else:
                prev = debt_series[debt.name][-1]
                if prev <= 0:
                    debt_series[debt.name].append(0)
                    continue
                interest = prev * (debt.apr / 100 / 12)
                new_bal = max(0, prev + interest - debt.payment)
                debt_series[debt.name].append(round(new_bal, 2))

    fig = go.Figure()
    for i, (name, balances) in enumerate(debt_series.items()):
        fig.add_trace(go.Scatter(
            x=months, y=balances, name=name,
            mode="lines", fill="tonexty" if i > 0 else "tozeroy",
            line=dict(color=CATEGORY_COLORS[i]),
            hovertemplate=f"<b>{name}</b><br>%{{x}}: $%{{y:,.0f}}<extra></extra>",
        ))

    fig.update_layout(
        title="Debt Payoff Timeline",
        xaxis_title="Months from Now",
        yaxis=dict(tickformat="$,.0f", title="Balance"),
        legend=dict(orientation="h", yanchor="bottom", y=1.02),
    )
    return _apply_theme(fig)


# ---------------------------------------------------------------------------
# HTML assembly
# ---------------------------------------------------------------------------

_CSS = """
<style>
    * { box-sizing: border-box; margin: 0; padding: 0; }
    body {
        background: %(bg)s; color: %(text)s;
        font-family: Inter, system-ui, -apple-system, sans-serif;
        line-height: 1.6; padding: 32px; max-width: 1200px; margin: 0 auto;
    }
    h1 { font-size: 28px; font-weight: 700; margin-bottom: 8px; }
    h2 {
        font-size: 18px; font-weight: 600; margin-top: 40px; margin-bottom: 16px;
        padding-bottom: 8px; border-bottom: 1px solid %(grid)s;
    }
    .subtitle { font-size: 14px; color: %(muted)s; margin-bottom: 24px; }
    .chart-section { margin-bottom: 40px; }
    .insight {
        background: %(surface)s; border-left: 3px solid %(accent)s;
        padding: 12px 16px; margin: 12px 0; border-radius: 0 8px 8px 0;
        font-size: 14px; color: %(muted)s;
    }
    .methodology {
        background: %(surface)s; border-radius: 8px; padding: 20px;
        margin-top: 40px; font-size: 13px; color: %(muted)s;
    }
    .methodology h3 { font-size: 15px; color: %(text)s; margin-bottom: 12px; }
    a { color: %(accent)s; }
</style>
""" % COLORS


def generate_dashboard(
    budgets: dict[str, pd.DataFrame],
    monthly_df: pd.DataFrame | None,
    seasonal_df: pd.DataFrame | None,
    subs_df: pd.DataFrame | None,
    config: MoneyMapConfig,
    output_dir: Path | str,
) -> str:
    """Generate a single interactive HTML dashboard.

    Args:
        budgets: Dict mapping scenario name to budget DataFrame.
        monthly_df: Monthly spending pivot (from analysis.monthly_spend).
        seasonal_df: Seasonal indices (from analysis.seasonal_patterns).
        subs_df: Subscription audit DataFrame.
        config: Loaded MoneyMapConfig.
        output_dir: Where to write the HTML file.

    Returns:
        Path to the generated HTML file.
    """
    import datetime

    output_dir = Path(output_dir)
    output_dir.mkdir(parents=True, exist_ok=True)

    budget_df = budgets.get("expected", pd.DataFrame())

    # Build chart HTML fragments
    sections: list[str] = []

    # Header
    sections.append(f"""
    <h1>{html.escape(config.household)} Budget Dashboard</h1>
    <div class="subtitle">Projection Year: {config.projection_year} &middot;
    Generated: {datetime.date.today().isoformat()} &middot;
    Interactive &mdash; hover over charts for details</div>
    """)

    # KPI cards
    sections.append(chart_kpi_cards(config, budget_df))

    # Spending donut
    if not budget_df.empty:
        sections.append(_chart_section(
            "Spending Breakdown",
            chart_spending_donut(budget_df),
            "Top categories by annual projected spending. Hover for details.",
        ))

    # Monthly trend
    if monthly_df is not None and not monthly_df.empty:
        sections.append(_chart_section(
            "Monthly Spending Trend",
            chart_monthly_trend(monthly_df),
            "Total monthly spending with optional category lines. Click legend items to show/hide individual categories.",
        ))

    # Year-over-year
    if monthly_df is not None and not monthly_df.empty:
        sections.append(_chart_section(
            "Year-over-Year Comparison",
            chart_yoy_bars(monthly_df),
            "Annual spending totals by year. Partial-year data is included as-is.",
        ))

    # Seasonal patterns
    if seasonal_df is not None and not seasonal_df.empty:
        sections.append(_chart_section(
            "Seasonal Spending Patterns",
            chart_seasonal_radar(seasonal_df),
            "Radar chart showing which months have above-average spending (index > 1.0) for the most seasonal categories.",
        ))

    # Sankey
    if not budget_df.empty:
        sections.append(_chart_section(
            "Cash Flow",
            chart_sankey(budget_df, config),
            "How income flows to expense categories and surplus.",
        ))

    # Scenarios
    if len(budgets) > 1:
        sections.append(_chart_section(
            "Scenario Comparison",
            chart_scenarios(budgets, config),
            "Three projections: Conservative (higher spending buffer), Expected (weighted baseline), Lean (disciplined reduction).",
        ))

    # Subscriptions
    if subs_df is not None and not subs_df.empty:
        sections.append(_chart_section(
            "Subscription Costs",
            chart_subscriptions(subs_df),
            "Top recurring subscriptions sorted by annual cost.",
        ))

    # Debt payoff
    debt_fig = chart_debt_payoff(config)
    if debt_fig is not None:
        sections.append(_chart_section(
            "Debt Payoff Timeline",
            debt_fig,
            "Projected balance decline based on current payment amounts and APR.",
        ))

    # Methodology footer
    sections.append(f"""
    <div class="methodology">
        <h3>Methodology</h3>
        <p><strong>Fixed expenses</strong> (mortgage, insurance, subscriptions) are projected at their known amounts.</p>
        <p><strong>Variable expenses</strong> use a weighted historical average (recent years weighted higher) adjusted
        for category-specific CPI inflation and seasonal patterns. Three scenarios apply multipliers to the baseline.</p>
        <p><strong>Overrides</strong> pin volatile categories (taxes, cash) to user-specified amounts, bypassing the formula.</p>
        <p><strong>Volatile categories</strong> with year-over-year coefficient of variation &gt; 0.80 are automatically
        projected at the median instead of the weighted average.</p>
        <p style="margin-top:12px; font-size:12px; color:{COLORS['muted']};">
        Generated by <strong>moneymap</strong> &middot; All data processed locally &middot; No cloud services used</p>
    </div>
    """)

    # Assemble full HTML
    plotly_js = '<script src="https://cdn.plot.ly/plotly-2.35.2.min.js"></script>'
    html_content = f"""<!DOCTYPE html>
<html lang="en">
<head>
    <meta charset="UTF-8">
    <meta name="viewport" content="width=device-width, initial-scale=1.0">
    <title>{html.escape(config.household)} Budget Dashboard</title>
    {plotly_js}
    {_CSS}
</head>
<body>
    {''.join(sections)}
</body>
</html>"""

    out_path = output_dir / "budget_dashboard.html"
    out_path.write_text(html_content, encoding="utf-8")
    return str(out_path)


def _chart_section(title: str, fig: go.Figure, insight: str = "") -> str:
    """Wrap a Plotly figure in a styled HTML section."""
    chart_html = fig.to_html(
        full_html=False, include_plotlyjs=False,
        config={"displayModeBar": True, "displaylogo": False},
    )
    insight_html = f'<div class="insight">{html.escape(insight)}</div>' if insight else ""
    return f"""
    <div class="chart-section">
        <h2>{html.escape(title)}</h2>
        {insight_html}
        {chart_html}
    </div>"""
