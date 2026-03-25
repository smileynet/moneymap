"""reports.py — Output generation for MoneyMap analysis results.

Produces three artifact types:
  1. Excel workbook (xlsxwriter): budget, debt schedule, income summary
  2. Chart PNGs (matplotlib): spending breakdown, YoY, debt payoff, income flow
  3. Markdown reports (Jinja2): rendered from templates in defaults/templates/

All functions read from DataFrames and MoneyMapConfig; no hardcoded data.
"""

from __future__ import annotations

import math
import subprocess
from pathlib import Path
from typing import Any

import matplotlib
matplotlib.use("Agg")  # headless — must be set before importing pyplot
import matplotlib.pyplot as plt
import matplotlib.ticker as mticker
import numpy as np
import pandas as pd
import xlsxwriter
from jinja2 import Environment, FileSystemLoader

from moneymap.config import MoneyMapConfig, defaults_path

# ---------------------------------------------------------------------------
# Constants
# ---------------------------------------------------------------------------

MONTHS = ["Jan", "Feb", "Mar", "Apr", "May", "Jun",
          "Jul", "Aug", "Sep", "Oct", "Nov", "Dec"]

# Palette: accessible, print-safe
_PALETTE = [
    "#2C5F8A", "#4EA86B", "#D4574B", "#E8923F",
    "#7B68B8", "#3BAA8F", "#94A3B0", "#F5C842",
]


# ---------------------------------------------------------------------------
# Excel workbook
# ---------------------------------------------------------------------------

def generate_xlsx(
    budget_df: pd.DataFrame,
    config: MoneyMapConfig,
    output_dir: Path | str,
) -> str:
    """Write a formatted Excel budget workbook.

    Produces three sheets:
      - Sheet 1 ``Budget``: section headers, monthly columns Jan–Dec,
        monthly average, annual totals, subtotals, grand total, surplus.
      - Sheet 2 ``Debt Schedule``: amortization summary from config.debts.
      - Sheet 3 ``Income``: income vs spending vs surplus breakdown.

    Args:
        budget_df: Expected-scenario budget DataFrame (row_type/section/
            category/description/Jan..Dec/monthly_avg/annual columns).
        config: Loaded MoneyMapConfig.
        output_dir: Directory where the .xlsx file is written.

    Returns:
        Path to the written workbook.
    """
    output_dir = Path(output_dir)
    output_dir.mkdir(parents=True, exist_ok=True)
    scenario = "expected"
    if not budget_df.empty and "scenario" in budget_df.columns:
        first = budget_df["scenario"].iloc[0]
        if pd.notna(first) and str(first).strip():
            scenario = str(first).strip()
    out_path = output_dir / f"budget_{config.projection_year}_{scenario}.xlsx"

    wb = xlsxwriter.Workbook(str(out_path))

    # ---- Shared formats ------------------------------------------------
    def _fmt(**kwargs: Any) -> Any:
        return wb.add_format(kwargs)

    title_fmt     = _fmt(bold=True, font_size=14, valign="vcenter")
    subtitle_fmt  = _fmt(italic=True, font_color="#555555")
    col_hdr_fmt   = _fmt(bold=True, bg_color="#2C5F8A", font_color="white",
                         bottom=1, align="center")
    currency_fmt  = _fmt(num_format="$#,##0", valign="vcenter")
    bold_curr_fmt = _fmt(num_format="$#,##0", bold=True, valign="vcenter")
    section_fmt   = _fmt(bold=True, bg_color="#E8F1F8", font_color="#113458",
                         bottom=1, font_size=11)
    subtotal_fmt  = _fmt(bold=True, num_format="$#,##0", top=1, bottom=1)
    total_fmt     = _fmt(bold=True, num_format="$#,##0", top=2, bottom=2,
                         bg_color="#F0F0F0")
    surplus_pos   = _fmt(bold=True, num_format="$#,##0", bg_color="#E8F5E9",
                         font_color="#1B5E20")
    surplus_neg   = _fmt(bold=True, num_format="$#,##0", bg_color="#FFEBEE",
                         font_color="#B71C1C")
    label_fmt     = _fmt(valign="vcenter")
    bold_fmt      = _fmt(bold=True, valign="vcenter")

    # ---- Sheet 1: Budget -----------------------------------------------
    ws = wb.add_worksheet("Budget")
    ws.set_column("A:A", 28)
    ws.set_column("B:B", 40)
    ws.set_column("C:P", 11)

    ws.write("A1", f"{config.household} — {config.projection_year} Budget", title_fmt)
    ws.write("A2", f"{scenario.title()} scenario", subtitle_fmt)

    # Column headers at row 3 (0-indexed row 2)
    headers = ["Section", "Description"] + MONTHS + ["Avg/Mo", "Annual"]
    for col, hdr in enumerate(headers):
        ws.write(2, col, hdr, col_hdr_fmt)

    # Data rows
    row = 3
    for _, rec in budget_df.iterrows():
        rt = rec.get("row_type", "item")
        monthly_vals = [rec.get(m, 0.0) for m in MONTHS]
        avg = rec.get("monthly_avg", 0.0)
        annual = rec.get("annual", 0.0)
        desc = rec.get("description", "")
        section = rec.get("section", "")

        if rt == "note":
            continue
        if rt == "blank":
            row += 1
            continue
        if rt == "header":
            section_lower = section.lower()
            if "essential" in section_lower:
                hdr_fmt = _fmt(bold=True, bg_color="#E8F1F8", font_color="#113458", bottom=1, font_size=11)
            elif "lifestyle" in section_lower:
                hdr_fmt = _fmt(bold=True, bg_color="#E8F5E9", font_color="#1B5E20", bottom=1, font_size=11)
            else:
                hdr_fmt = _fmt(bold=True, bg_color="#D0D0D0", font_color="#000000", bottom=1, font_size=11)
            ws.merge_range(row, 0, row, len(headers) - 1, desc, hdr_fmt)
            row += 1
            continue
        if rt in ("subtotal", "total"):
            fmt = total_fmt if rt == "total" else subtotal_fmt
            ws.write(row, 0, section, fmt)
            ws.write(row, 1, desc, fmt)
            for col_off, val in enumerate(monthly_vals):
                ws.write(row, 2 + col_off, val or 0.0, fmt)
            ws.write(row, 14, avg or 0.0, fmt)
            ws.write(row, 15, annual or 0.0, fmt)
            row += 1
            continue
        # item / note
        ws.write(row, 0, section, label_fmt)
        ws.write(row, 1, desc, label_fmt)
        for col_off, val in enumerate(monthly_vals):
            ws.write(row, 2 + col_off, val or 0.0, currency_fmt)
        ws.write(row, 14, avg or 0.0, currency_fmt)
        ws.write(row, 15, annual or 0.0, currency_fmt)
        row += 1

    # Surplus row
    total_spending = budget_df.loc[
        budget_df["row_type"] == "total", "annual"
    ].sum() if not budget_df.empty else 0.0
    surplus = config.income - total_spending
    sur_fmt = surplus_pos if surplus >= 0 else surplus_neg
    row += 1
    ws.write(row, 0, "Income", bold_fmt)
    ws.write(row, 1, "Gross Income", bold_fmt)
    ws.write(row, 15, config.income, bold_curr_fmt)
    row += 1
    ws.write(row, 0, "Surplus / (Deficit)", bold_fmt)
    ws.write(row, 15, surplus, sur_fmt)

    # ---- Sheet 2: Debt Schedule ----------------------------------------
    ws2 = wb.add_worksheet("Debt Schedule")
    ws2.set_column("A:A", 28)
    ws2.set_column("B:F", 16)
    ws2.write("A1", "Debt Payoff Schedule", title_fmt)

    debt_headers = ["Debt", "Balance", "APR (%)", "Monthly Payment",
                    "Min Payment", "Est. Payoff (mo)"]
    for col, hdr in enumerate(debt_headers):
        ws2.write(2, col, hdr, col_hdr_fmt)

    for i, debt in enumerate(config.debts):
        r = 3 + i
        monthly_rate = debt.apr / 12.0  # apr is decimal (e.g. 0.20 = 20%)
        monthly_interest = debt.balance * monthly_rate
        if monthly_rate > 0 and debt.payment > monthly_interest:
            try:
                months_to_payoff = int(
                    math.ceil(
                        math.log(debt.payment / (debt.payment - monthly_interest))
                        / math.log(1 + monthly_rate)
                    )
                )
            except (ValueError, ZeroDivisionError):
                months_to_payoff = 0
        elif debt.payment <= monthly_interest and debt.payment > 0:
            months_to_payoff = -1  # Never
        elif debt.payment > 0:
            months_to_payoff = int(np.ceil(debt.balance / debt.payment))
        else:
            months_to_payoff = 0

        ws2.write(r, 0, debt.name, label_fmt)
        ws2.write(r, 1, debt.balance, currency_fmt)
        ws2.write(r, 2, debt.apr, _fmt(num_format="0.00%"))
        ws2.write(r, 3, debt.payment, currency_fmt)
        ws2.write(r, 4, debt.min_payment or debt.payment, currency_fmt)
        payoff_display = "Never" if months_to_payoff == -1 else (months_to_payoff or "")
        ws2.write(r, 5, payoff_display, label_fmt)

    # ---- Sheet 3: Income Summary ---------------------------------------
    ws3 = wb.add_worksheet("Income")
    ws3.set_column("A:A", 30)
    ws3.set_column("B:B", 18)
    ws3.write("A1", "Income & Spending Summary", title_fmt)

    summary_rows = [
        ("Gross Income", config.income),
        ("Total Spending", total_spending),
        ("Surplus / (Deficit)", surplus),
        ("Savings Rate", surplus / config.income if config.income else 0.0),
    ]
    for i, (label, val) in enumerate(summary_rows):
        r = 3 + i
        ws3.write(r, 0, label, bold_fmt)
        if label == "Savings Rate":
            ws3.write(r, 1, val, _fmt(num_format="0.0%", bold=True))
        elif label == "Surplus / (Deficit)":
            ws3.write(r, 1, val, sur_fmt)
        else:
            ws3.write(r, 1, val, bold_curr_fmt)

    wb.close()
    return str(out_path)


# ---------------------------------------------------------------------------
# Charts
# ---------------------------------------------------------------------------

def generate_charts(
    budget_df: pd.DataFrame,
    monthly_df: pd.DataFrame | None,
    config: MoneyMapConfig,
    output_dir: Path | str,
) -> list[str]:
    """Generate chart PNGs from budget and monthly transaction data.

    Produces up to four charts:
      - ``spending_breakdown.png``: Donut chart of spending by top-level section.
      - ``year_over_year.png``: Grouped bar chart of annual spending by year.
      - ``debt_payoff.png``: Stacked area of debt balance over time (skipped
        if config has no debts).
      - ``income_flow.png``: Horizontal bar of income vs spending vs surplus.

    Args:
        budget_df: Expected-scenario budget DataFrame.
        monthly_df: Monthly transactions DataFrame (date/year/month/
            category/amount columns). May be None if not yet available.
        config: Loaded MoneyMapConfig.
        output_dir: Directory where PNGs are written.

    Returns:
        List of Path objects for each chart written.
    """
    output_dir = Path(output_dir)
    output_dir.mkdir(parents=True, exist_ok=True)
    written: list[str] = []

    # ---- 1. Spending breakdown (donut) ---------------------------------
    written.append(str(_chart_donut(budget_df, config, output_dir)))

    # ---- 2. Year-over-year (bar) ---------------------------------------
    # Always write the file; placeholder when data absent
    written.append(str(_chart_yoy(monthly_df, config, output_dir)))

    # ---- 3. Debt payoff (stacked area) ---------------------------------
    if config.debts:
        written.append(str(_chart_debt(config, output_dir)))

    # ---- 4. Income flow (horizontal bar) -------------------------------
    written.append(str(_chart_income_flow(budget_df, config, output_dir)))

    return [p for p in written if p is not None]


def _chart_donut(
    budget_df: pd.DataFrame,
    config: MoneyMapConfig,
    output_dir: Path,
) -> Path:
    """Donut chart: spending by section as percentage of income."""
    out = output_dir / "spending_breakdown.png"

    # Guard: empty or missing columns
    if budget_df.empty or "row_type" not in budget_df.columns:
        items = pd.DataFrame()
    else:
        items = budget_df[budget_df["row_type"] == "item"].copy()
    if items.empty or "annual" not in items.columns:
        # Write a blank placeholder rather than crashing
        fig, ax = plt.subplots(figsize=(8, 8))
        ax.text(0.5, 0.5, "No spending data", ha="center", va="center",
                fontsize=14, transform=ax.transAxes)
        fig.savefig(str(out), dpi=150, bbox_inches="tight", facecolor="white")
        plt.close(fig)
        return out

    by_section = (
        items.groupby("section", as_index=False)["annual"]
        .sum()
        .sort_values("annual", ascending=False)
    )
    by_section = by_section[by_section["annual"] > 0]

    total_spending = by_section["annual"].sum()
    surplus = config.income - total_spending
    surplus_pct = surplus / config.income * 100 if config.income else 0.0

    sizes = by_section["annual"].tolist()
    labels = by_section["section"].tolist()
    colors = _PALETTE[: len(sizes)]

    fig, ax = plt.subplots(figsize=(10, 10), dpi=200)
    fig.patch.set_facecolor("white")
    ax.set_facecolor("white")

    wedges, _ = ax.pie(
        sizes,
        labels=None,
        startangle=90,
        colors=colors,
        wedgeprops=dict(width=0.38, edgecolor="white", linewidth=2),
        counterclock=False,
    )

    # Center annotation: surplus
    surplus_k = surplus / 1000
    ax.text(0, 0.07, f"${surplus_k:,.0f}K", ha="center", va="center",
            fontsize=34, fontweight="bold", color="#1A1A1A")
    ax.text(0, -0.10, f"Surplus ({surplus_pct:.1f}%)", ha="center", va="center",
            fontsize=13, color="#666666")

    # Radial labels
    cumulative = 90.0
    for wedge, label, val in zip(wedges, labels, sizes):
        span = val / sum(sizes) * 360.0
        mid = cumulative - span / 2
        cumulative -= span
        rad = np.deg2rad(mid)
        r_label = 0.78
        x = r_label * np.cos(rad)
        y = r_label * np.sin(rad)
        ha = "left" if x >= 0 else "right"
        pct = val / config.income * 100 if config.income else 0.0
        val_k = val / 1000
        ax.text(x, y, f"{label}\n${val_k:,.0f}K ({pct:.1f}%)",
                ha=ha, va="center", fontsize=9, color="#1A1A1A",
                multialignment="center")

    ax.set_title(
        f"{config.household} — {config.projection_year} Projected Spending",
        fontsize=14, fontweight="bold", color="#1A1A1A", pad=20,
    )

    plt.tight_layout()
    fig.savefig(str(out), dpi=200, bbox_inches="tight", facecolor="white")
    plt.close(fig)
    return out


def _chart_yoy(
    monthly_df: pd.DataFrame | None,
    config: MoneyMapConfig,
    output_dir: Path,
) -> Path:
    """Bar chart of annual spending by year from monthly transaction history."""
    out = output_dir / "year_over_year.png"

    # Placeholder when no data available
    if monthly_df is None or (hasattr(monthly_df, 'empty') and monthly_df.empty):
        fig, ax = plt.subplots(figsize=(10, 6))
        ax.text(0.5, 0.5, "No transaction data available", ha="center", va="center",
                fontsize=14, transform=ax.transAxes)
        ax.axis("off")
        fig.savefig(str(out), dpi=150, bbox_inches="tight", facecolor="white")
        plt.close(fig)
        return out
    if "year" not in monthly_df.columns or "amount" not in monthly_df.columns:
        fig, ax = plt.subplots(figsize=(10, 6))
        ax.text(0.5, 0.5, "No transaction data available", ha="center", va="center",
                fontsize=14, transform=ax.transAxes)
        ax.axis("off")
        fig.savefig(str(out), dpi=150, bbox_inches="tight", facecolor="white")
        plt.close(fig)
        return out

    # Filter to years with >6 months of data
    if "month" in monthly_df.columns:
        months_per_year = monthly_df.groupby("year")["month"].nunique()
    else:
        months_per_year = monthly_df.groupby("year")["amount"].count()
    valid_years = months_per_year[months_per_year > 6].index
    filtered = monthly_df[monthly_df["year"].isin(valid_years)]
    if filtered.empty:
        fig, ax = plt.subplots(figsize=(10, 6))
        ax.text(0.5, 0.5, "Insufficient data (need >6 months per year)",
                ha="center", va="center", fontsize=14, transform=ax.transAxes)
        ax.axis("off")
        fig.savefig(str(out), dpi=150, bbox_inches="tight", facecolor="white")
        plt.close(fig)
        return out

    annual = (
        filtered.groupby("year")["amount"]
        .sum()
        .reset_index()
        .sort_values("year")
    )

    fig, ax = plt.subplots(figsize=(10, 6), dpi=150)
    fig.patch.set_facecolor("white")
    ax.set_facecolor("white")

    bars = ax.bar(
        annual["year"].astype(str),
        annual["amount"],
        color=_PALETTE[0],
        edgecolor="white",
        linewidth=0.8,
    )
    ax.bar_label(bars, labels=[f"${v:,.0f}" for v in annual["amount"]],
                 padding=4, fontsize=9)

    ax.yaxis.set_major_formatter(mticker.FuncFormatter(lambda v, _: f"${v:,.0f}"))
    ax.spines["top"].set_visible(False)
    ax.spines["right"].set_visible(False)
    ax.yaxis.grid(True, color="#e0e0e0", linewidth=0.7)
    ax.set_axisbelow(True)
    ax.set_title("Year-over-Year Annual Spending",
                 fontsize=14, fontweight="bold", loc="left")
    ax.set_xlabel("Year", fontsize=11)
    ax.set_ylabel("Annual Spending", fontsize=11)

    plt.tight_layout()
    fig.savefig(str(out), dpi=150, bbox_inches="tight", facecolor="white")
    plt.close(fig)
    return out


def _chart_debt(config: MoneyMapConfig, output_dir: Path) -> Path:
    """Stacked area chart of monthly debt balances until all debts cleared."""
    out = output_dir / "debt_payoff.png"

    # Simulate month-by-month paydown for each debt
    # Horizon: enough months to clear all debts, capped at 10 years
    max_months = 120
    debt_series: dict[str, list[float]] = {}

    for debt in config.debts:
        balance = debt.balance
        monthly_rate = debt.apr / 12.0  # apr is already a decimal (e.g. 0.20)
        payment = debt.payment
        series: list[float] = []
        for _ in range(max_months):
            if balance <= 0:
                series.append(0.0)
            else:
                series.append(balance)
                interest = balance * monthly_rate
                principal = max(payment - interest, 0.0)
                balance = max(balance - principal, 0.0)
        debt_series[debt.name] = series

    # Truncate to when all balances reach zero
    total_series = [sum(v[i] for v in debt_series.values()) for i in range(max_months)]
    last_nonzero = next(
        (i for i in range(max_months - 1, -1, -1) if total_series[i] > 0),
        0,
    )
    horizon = min(last_nonzero + 2, max_months)

    x = np.arange(horizon)
    names = list(debt_series.keys())
    arrays = [np.array(debt_series[n][:horizon]) for n in names]
    colors = _PALETTE[: len(names)]

    fig, ax = plt.subplots(figsize=(12, 6), dpi=150)
    fig.patch.set_facecolor("white")
    ax.set_facecolor("white")

    ax.stackplot(x, *arrays, labels=names, colors=colors, alpha=0.85)

    ax.yaxis.set_major_formatter(mticker.FuncFormatter(lambda v, _: f"${v:,.0f}"))
    ax.spines["top"].set_visible(False)
    ax.spines["right"].set_visible(False)
    ax.yaxis.grid(True, color="#e0e0e0", linewidth=0.7)
    ax.set_axisbelow(True)
    ax.set_xlabel("Month", fontsize=11)
    ax.set_ylabel("Outstanding Balance", fontsize=11)
    ax.set_title("Debt Payoff Timeline",
                 fontsize=14, fontweight="bold", loc="left")
    ax.legend(loc="upper right", fontsize=9, frameon=True,
              framealpha=0.9, edgecolor="#cccccc")

    plt.tight_layout()
    fig.savefig(str(out), dpi=150, bbox_inches="tight", facecolor="white")
    plt.close(fig)
    return out


def _chart_income_flow(
    budget_df: pd.DataFrame,
    config: MoneyMapConfig,
    output_dir: Path,
) -> Path:
    """Horizontal bar: income vs total spending vs surplus."""
    out = output_dir / "income_flow.png"

    if not budget_df.empty and "row_type" in budget_df.columns and "annual" in budget_df.columns:
        total_spending = budget_df.loc[budget_df["row_type"] == "total", "annual"].sum()
    else:
        total_spending = 0.0
    surplus = config.income - total_spending

    labels = ["Gross Income", "Total Spending", "Surplus"]
    values = [config.income, total_spending, surplus]
    colors = [_PALETTE[0], _PALETTE[2], _PALETTE[1] if surplus >= 0 else _PALETTE[2]]

    fig, ax = plt.subplots(figsize=(9, 4), dpi=150)
    fig.patch.set_facecolor("white")
    ax.set_facecolor("white")

    bars = ax.barh(labels, values, color=colors, edgecolor="white", linewidth=0.8)
    ax.bar_label(bars, labels=[f"${v:,.0f}" for v in values],
                 padding=6, fontsize=11, fontweight="bold")

    ax.xaxis.set_major_formatter(mticker.FuncFormatter(lambda v, _: f"${v:,.0f}"))
    ax.spines["top"].set_visible(False)
    ax.spines["right"].set_visible(False)
    ax.xaxis.grid(True, color="#e0e0e0", linewidth=0.7)
    ax.set_axisbelow(True)
    ax.set_title("Income Flow", fontsize=14, fontweight="bold", loc="left")

    plt.tight_layout()
    fig.savefig(str(out), dpi=150, bbox_inches="tight", facecolor="white")
    plt.close(fig)
    return out


# ---------------------------------------------------------------------------
# Markdown report generation
# ---------------------------------------------------------------------------

def _jinja_env(working_dir: Path | None) -> Environment:
    """Build a Jinja2 environment searching working_dir override then package defaults."""
    pkg_templates = defaults_path() / "templates"
    search_paths: list[str] = []
    if working_dir is not None:
        user_templates = Path(working_dir) / "templates"
        if user_templates.exists():
            search_paths.append(str(user_templates))
    search_paths.append(str(pkg_templates))

    return Environment(
        loader=FileSystemLoader(search_paths),
        # No undefined= set -- Jinja2 will raise on missing variables,
        # which is what we want (forces us to pass all template data).
        autoescape=False,
    )


def generate_reports(
    budget_df: pd.DataFrame,
    analysis_data: dict[str, Any],
    config: MoneyMapConfig,
    output_dir: Path | str,
    working_dir: Path | str | None = None,
    budgets: dict[str, pd.DataFrame] | None = None,
) -> list[str]:
    """Render Jinja2 Markdown templates and optionally convert to .docx.

    Templates are resolved from ``working_dir/templates/`` first, then
    ``moneymap/defaults/templates/``. Each template receives a rich context
    dict populated from the DataFrames and config; no data is hardcoded.

    Writes one ``.md`` file per template. If ``pandoc`` is available on PATH,
    also writes a ``.docx`` version.

    Args:
        budget_df: Expected-scenario budget DataFrame.
        analysis_data: Dict with ``categories`` (DataFrame: name/annual/
            monthly_avg/yoy_change) and ``subscriptions`` (DataFrame:
            description/monthly_cost/annual_cost/category/flags).
        config: Loaded MoneyMapConfig.
        output_dir: Directory where report files are written.
        working_dir: Optional directory to check for template overrides.

    Returns:
        List of Paths for each file written (both .md and .docx).
    """
    import datetime

    output_dir = Path(output_dir)
    output_dir.mkdir(parents=True, exist_ok=True)

    env = _jinja_env(working_dir)

    # Build template context
    total_spending = (
        budget_df.loc[budget_df["row_type"] == "total", "annual"].sum()
        if not budget_df.empty else 0.0
    )
    surplus = config.income - total_spending
    surplus_pct = surplus / config.income * 100 if config.income else 0.0

    # Categories list from analysis_data (year_over_year DataFrame)
    cat_df: pd.DataFrame = analysis_data.get("categories", pd.DataFrame())
    categories: list[dict] = []
    if not cat_df.empty and "category" in cat_df.columns:
        # Find the most recent full year column for 'annual'
        year_cols = [c for c in cat_df.columns if c.isdigit()]
        most_recent = max(year_cols) if year_cols else None
        for _, row in cat_df.iterrows():
            annual = float(row[most_recent]) if most_recent else 0.0
            gr = row.get("growth_rate")
            categories.append({
                "name": str(row["category"]),
                "annual": annual,
                "monthly_avg": round(annual / 12, 2),
                "yoy_change": round(float(gr) * 100, 1) if gr is not None and gr == gr else None,
            })
        categories.sort(key=lambda c: c["annual"], reverse=True)

    # Subscriptions
    subs_df: pd.DataFrame = analysis_data.get("subscriptions", pd.DataFrame())
    subscriptions = subs_df.to_dict("records") if not subs_df.empty else []
    total_annual_subs = (
        subs_df["annual_cost"].sum() if "annual_cost" in subs_df.columns else 0.0
    )

    # Scenarios: read actual totals from budget DataFrames when available
    scenario_map: dict[str, dict[str, float]] = {}
    if budgets:
        for scenario_name, sdf in budgets.items():
            if sdf is not None and not sdf.empty:
                gt = sdf.loc[sdf["row_type"] == "grand_total", "annual"]
                scen_spending = float(gt.iloc[0]) if not gt.empty else total_spending
                scenario_map[scenario_name] = {
                    "spending": scen_spending,
                    "surplus": config.income - scen_spending,
                }
    if not scenario_map:
        # Fall back to multiplier-based estimate
        for scenario_name, multiplier in config.projection.scenarios.items():
            projected = total_spending * multiplier
            scenario_map[scenario_name] = {
                "spending": projected,
                "surplus": config.income - projected,
            }

    # Top categories (for financial_literacy_guide)
    top_categories = sorted(categories, key=lambda c: c.get("annual", 0), reverse=True)[:5]

    ctx: dict[str, Any] = {
        "household": config.household,
        "income": config.income,
        "projection_year": config.projection_year,
        "date": datetime.date.today().isoformat(),
        "total_spending": total_spending,
        "surplus": surplus,
        "surplus_pct": surplus_pct,
        "scenarios": scenario_map,
        "categories": categories,
        "top_categories": top_categories,
        "debts": config.debts,
        "subscriptions": subscriptions,
        "total_annual_subs": total_annual_subs,
        # Alias used by subscription_review.md template
        "total_annual": total_annual_subs,
        # Compute potential savings from subscriptions flagged 'cancel'
        "potential_savings": sum(
            s.get("annual_cost", 0.0)
            for s in subscriptions
            if "cancel" in str(s.get("flags", ""))
        ),
    }

    written: list[str] = []
    # Use fixed template list; only render templates that exist in the search path.
    _FIXED_TEMPLATES = [
        "budget_analysis.md",
        "subscription_review.md",
        "advisor_data_export.md",
        "financial_literacy_guide.md",
    ]
    for tmpl_name in _FIXED_TEMPLATES:
        try:
            tmpl = env.get_template(tmpl_name)
            rendered = tmpl.render(**ctx)
        except Exception as exc:  # noqa: BLE001
            # Template not found or render error — skip silently
            import warnings
            warnings.warn(f"Template {tmpl_name} failed: {exc}", stacklevel=2)
            continue

        out_md = output_dir / tmpl_name
        out_md.write_text(rendered, encoding="utf-8")
        written.append(str(out_md))

        # Optionally produce .docx via pandoc
        docx_path = out_md.with_suffix(".docx")
        try:
            subprocess.run(
                ["pandoc", str(out_md), "-o", str(docx_path)],
                check=True,
                capture_output=True,
            )
        except (FileNotFoundError, subprocess.CalledProcessError):
            # pandoc not available or conversion failed — .md is sufficient
            pass

    return written


def _list_templates(env: Environment) -> list[str]:
    """Return template names from the Jinja2 environment loader."""
    try:
        return env.loader.list_templates()  # type: ignore[union-attr]
    except TypeError:
        return []


# ---------------------------------------------------------------------------
# Orchestrator
# ---------------------------------------------------------------------------

def generate_all(
    budgets: dict[str, pd.DataFrame],
    monthly_df: pd.DataFrame | None,
    recurring_df: pd.DataFrame | None,
    subs_df: pd.DataFrame | None,
    config: MoneyMapConfig,
    output_dir: Path | str,
    working_dir: Path | str | None = None,
    analysis_data: dict[str, Any] | None = None,
) -> dict[str, list[str]]:
    """Run all report generators and return paths grouped by type.

    Args:
        budgets: Dict mapping scenario name to budget DataFrame.
        monthly_df: Monthly transactions DataFrame or None.
        recurring_df: Recurring-items DataFrame or None.
        subs_df: Subscriptions DataFrame or None.
        config: Loaded MoneyMapConfig.
        output_dir: Root output directory.
        working_dir: Optional directory for config/template overrides.
        analysis_data: Optional dict with 'categories', 'subscriptions', etc.

    Returns:
        Dict mapping output type to list of file paths.
    """
    output_dir = Path(output_dir)
    output_dir.mkdir(parents=True, exist_ok=True)

    budget_df = budgets.get("expected", pd.DataFrame())

    # 1. Excel workbook (in reports/ subdir)
    reports_dir = output_dir / "reports"
    reports_dir.mkdir(parents=True, exist_ok=True)
    xlsx_paths: list[str] = []
    for scenario_name, df in budgets.items():
        if df is None or (hasattr(df, "empty") and df.empty):
            continue
        try:
            xlsx_paths.append(generate_xlsx(df, config, reports_dir))
        except Exception as exc:  # noqa: BLE001
            import warnings
            warnings.warn(f"generate_xlsx failed for {scenario_name}: {exc}", stacklevel=2)

    # 2. Charts (in charts/ subdir)
    charts_dir = output_dir / "charts"
    charts_dir.mkdir(parents=True, exist_ok=True)
    chart_paths: list[str] = []
    try:
        chart_paths = generate_charts(budget_df, monthly_df, config, charts_dir)
    except Exception as exc:  # noqa: BLE001
        import warnings
        warnings.warn(f"generate_charts failed: {exc}", stacklevel=2)

    # 3. Markdown reports
    if analysis_data is None:
        analysis_data = {}
    if subs_df is not None and "subscriptions" not in analysis_data:
        analysis_data["subscriptions"] = subs_df
    report_paths: list[str] = []
    try:
        report_paths = generate_reports(budget_df, analysis_data, config,
                                        reports_dir, working_dir, budgets=budgets)
    except Exception as exc:  # noqa: BLE001
        import warnings
        warnings.warn(f"generate_reports failed: {exc}", stacklevel=2)

    return {"xlsx": xlsx_paths, "charts": chart_paths, "reports": report_paths}
