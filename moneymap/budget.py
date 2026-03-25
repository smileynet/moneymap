"""budget.py — Budget assembly from fixed and variable projections.

Walks the taxonomy YAML (tiers → sections → categories) to build structured
budget DataFrames with header, item, subtotal, total, grand_total, and note rows.

Each call to build_budget produces one scenario.  build_all_scenarios runs all
scenarios defined in config.projection.scenarios.  write_budget_csvs persists
them to disk.

Taxonomy contract (from taxonomy.yaml):
    tiers:
      <tier_key>:
        <section_key>:
          - CategoryName
          - ...

Display names are derived from keys by replacing underscores with spaces and
title-casing (e.g. 'other_essentials' → 'Other Essentials').
"""
from __future__ import annotations

from pathlib import Path
from typing import Any, TYPE_CHECKING

import pandas as pd

if TYPE_CHECKING:
    from moneymap.config import MoneyMapConfig

MONTHS = ["Jan", "Feb", "Mar", "Apr", "May", "Jun",
          "Jul", "Aug", "Sep", "Oct", "Nov", "Dec"]

BUDGET_COLUMNS = (
    ["row_type", "section", "category", "description"]
    + MONTHS
    + ["monthly_avg", "annual", "note"]
)


# ---------------------------------------------------------------------------
# Monthly arithmetic helpers
# ---------------------------------------------------------------------------

def _zero_monthly() -> dict[str, float]:
    return {m: 0.0 for m in MONTHS}


def _add_monthly(a: dict[str, float], b: dict[str, float]) -> dict[str, float]:
    return {m: a[m] + b[m] for m in MONTHS}


def _sum_monthly(items: list[dict[str, float]]) -> dict[str, float]:
    total = _zero_monthly()
    for item in items:
        total = _add_monthly(total, item)
    return total


def _monthly_annual(m: dict[str, float]) -> float:
    return sum(m.values())


def _monthly_avg(m: dict[str, float]) -> float:
    return _monthly_annual(m) / 12.0


# ---------------------------------------------------------------------------
# DataFrame lookup helpers
# ---------------------------------------------------------------------------

def _fixed_monthly_for_category(
    fixed_df: pd.DataFrame, category: str
) -> dict[str, float]:
    """Sum monthly fixed amounts across all rows matching the given category.

    A single category can have multiple fixed rows (e.g. multiple bill items
    tagged as 'Utilities'). All are summed.
    """
    if fixed_df.empty or "category" not in fixed_df.columns:
        return _zero_monthly()
    mask = fixed_df["category"] == category
    if not mask.any():
        return _zero_monthly()
    total = _zero_monthly()
    for _, row in fixed_df[mask].iterrows():
        for m in MONTHS:
            total[m] += float(row.get(m, 0.0) or 0.0)
    return total


def _variable_monthly_for_category(
    variable_df: pd.DataFrame, category: str, scenario: str
) -> dict[str, float]:
    """Sum monthly variable amounts for a category under the given scenario.

    Column convention in variable_df: '{scenario}_{month}' e.g. 'expected_Jan'.
    """
    if variable_df.empty or "category" not in variable_df.columns:
        return _zero_monthly()
    mask = variable_df["category"] == category
    if not mask.any():
        return _zero_monthly()
    total = _zero_monthly()
    for _, row in variable_df[mask].iterrows():
        for m in MONTHS:
            col = f"{scenario}_{m}"
            total[m] += float(row.get(col, 0.0) or 0.0)
    return total


def _category_monthly(
    fixed_df: pd.DataFrame,
    variable_df: pd.DataFrame,
    category: str,
    scenario: str,
) -> dict[str, float]:
    """Combine fixed and variable monthly amounts for a category.

    Both layers are additive. The fixed layer models known bills; the variable
    layer models historical-weighted spending. For most categories only one
    layer will have non-zero values, but categories like 'Pet expenses' can
    appear in both (e.g. a known monthly boarding fee plus variable vet spend).
    """
    fixed = _fixed_monthly_for_category(fixed_df, category)
    variable = _variable_monthly_for_category(variable_df, category, scenario)
    return _add_monthly(fixed, variable)


# ---------------------------------------------------------------------------
# Row constructors
# ---------------------------------------------------------------------------

def _item_row(
    section: str,
    category: str,
    description: str,
    monthly: dict[str, float],
    note: str = "",
) -> dict:
    return {
        "row_type": "item",
        "section": section,
        "category": category,
        "description": description,
        **{m: round(monthly[m], 2) for m in MONTHS},
        "monthly_avg": round(_monthly_avg(monthly), 2),
        "annual": round(_monthly_annual(monthly), 2),
        "note": note,
    }


def _subtotal_row(
    section: str, description: str, monthly: dict[str, float]
) -> dict:
    return {
        "row_type": "subtotal",
        "section": section,
        "category": "",
        "description": f"Subtotal: {description}",
        **{m: round(monthly[m], 2) for m in MONTHS},
        "monthly_avg": round(_monthly_avg(monthly), 2),
        "annual": round(_monthly_annual(monthly), 2),
        "note": "",
    }


def _total_row(label: str, monthly: dict[str, float]) -> dict:
    return {
        "row_type": "total",
        "section": label,
        "category": "",
        "description": label,
        **{m: round(monthly[m], 2) for m in MONTHS},
        "monthly_avg": round(_monthly_avg(monthly), 2),
        "annual": round(_monthly_annual(monthly), 2),
        "note": "",
    }


def _grand_total_row(monthly: dict[str, float]) -> dict:
    row = _total_row("GRAND TOTAL", monthly)
    row["row_type"] = "grand_total"
    return row


def _header_row(label: str) -> dict:
    # Month values are 0.0; monthly_avg and annual are empty strings so that
    # spreadsheet consumers can distinguish structural rows from numeric rows.
    return {
        "row_type": "header",
        "section": label,
        "category": "",
        "description": label,
        **_zero_monthly(),
        "monthly_avg": "",
        "annual": "",
        "note": "",
    }


def _note_row(text: str) -> dict:
    return {
        "row_type": "note",
        "section": "",
        "category": "",
        "description": text,
        **_zero_monthly(),
        "monthly_avg": "",
        "annual": "",
        "note": "",
    }


# ---------------------------------------------------------------------------
# Main budget builder
# ---------------------------------------------------------------------------

def _display_name(key: str) -> str:
    """Convert a snake_case taxonomy key to a Title Case display label."""
    return key.replace("_", " ").title()


def build_budget(
    fixed_df: pd.DataFrame,
    variable_df: pd.DataFrame,
    taxonomy: dict[str, Any],
    config: "MoneyMapConfig",
    scenario: str,
) -> pd.DataFrame:
    """Build a full budget DataFrame for one scenario.

    Walks taxonomy['tiers'] → tier → section → categories. For each category,
    sums fixed + variable monthly amounts for the given scenario. Produces
    header, item, subtotal, total, and grand_total rows, then appends an
    income-vs-surplus summary.

    Args:
        fixed_df:    Output of project_fixed(). Must have columns:
                     payee, category, Jan..Dec, monthly_avg, annual.
        variable_df: Output of project_variable(). Must have columns:
                     category, {scenario}_{month}, {scenario}_annual, etc.
        taxonomy:    Loaded from load_taxonomy(). Structure:
                     {'tiers': {tier: {section: [category, ...]}}}
        config:      MoneyMapConfig; income is used for the surplus summary.
        scenario:    Key from config.projection.scenarios (e.g. 'expected').

    Returns:
        DataFrame with columns: row_type, section, category, description,
        Jan..Dec, monthly_avg, annual, note.
        Non-numeric rows (header, note) have empty strings for monthly_avg
        and annual so downstream consumers can filter them cleanly.
    """
    rows: list[dict] = []
    tiers = taxonomy.get("tiers", {})
    tier_totals: list[dict[str, float]] = []

    for tier_key, sections in tiers.items():
        if not isinstance(sections, dict):
            continue

        tier_display = _display_name(tier_key).upper()
        rows.append(_header_row(tier_display))

        section_totals: list[dict[str, float]] = []

        for section_key, categories in sections.items():
            if not isinstance(categories, list):
                continue

            section_display = _display_name(section_key)
            rows.append(_header_row(section_display))

            section_monthly = _zero_monthly()

            for cat in categories:
                cat_str = str(cat)
                monthly = _category_monthly(fixed_df, variable_df, cat_str, scenario)
                rows.append(
                    _item_row(section_display, cat_str, cat_str, monthly)
                )
                section_monthly = _add_monthly(section_monthly, monthly)

            rows.append(_subtotal_row(section_display, section_display, section_monthly))
            section_totals.append(section_monthly)

        # Tier total aggregates all sections within this tier
        tier_monthly = _sum_monthly(section_totals)
        rows.append(_total_row(f"TOTAL {tier_display}", tier_monthly))
        tier_totals.append(tier_monthly)

    # Grand total across all tiers
    grand_monthly = _sum_monthly(tier_totals)
    rows.append(_grand_total_row(grand_monthly))

    # Income vs. spending summary
    grand_annual = _monthly_annual(grand_monthly)
    income = float(config.income)
    surplus = income - grand_annual
    surplus_pct = (surplus / income * 100.0) if income else 0.0

    rows.append(_header_row("INCOME VS SPENDING SUMMARY"))
    rows.append(_note_row(f"Estimated income: ${income:,.0f}"))
    rows.append(_note_row(f"Total projected spending ({scenario}): ${grand_annual:,.0f}"))
    rows.append(_note_row(f"Projected surplus / (deficit): ${surplus:,.0f}"))
    rows.append(_note_row(f"Surplus as % of income: {surplus_pct:.1f}%"))

    return pd.DataFrame(rows, columns=BUDGET_COLUMNS)


# ---------------------------------------------------------------------------
# Scenario builder and CSV writer
# ---------------------------------------------------------------------------

def build_all_scenarios(
    fixed_df: pd.DataFrame,
    variable_df: pd.DataFrame,
    taxonomy: dict[str, Any],
    config: "MoneyMapConfig",
) -> dict[str, pd.DataFrame]:
    """Build a budget DataFrame for every scenario in config.projection.scenarios.

    Returns a dict mapping scenario name → DataFrame (same shape as
    build_budget output for each scenario).
    """
    return {
        scenario: build_budget(fixed_df, variable_df, taxonomy, config, scenario)
        for scenario in config.projection.scenarios
    }


def write_budget_csvs(
    budgets: dict[str, pd.DataFrame], output_dir: str | Path
) -> None:
    """Write each scenario budget to output_dir/budget_{scenario}.csv.

    Creates output_dir if it does not exist.  Files are overwritten if present.
    """
    out = Path(output_dir)
    out.mkdir(parents=True, exist_ok=True)
    for scenario, df in budgets.items():
        path = out / f"budget_{scenario}.csv"
        df.to_csv(path, index=False)
