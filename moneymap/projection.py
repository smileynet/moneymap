"""projection.py — Budget projection engine for MoneyMap.

Two projection layers:
  Fixed    — known recurring bills, debt payoffs, and auto-detected fixed expenses.
  Variable — historical-weighted projections per category with inflation and
             scenario multipliers, distributed across months via seasonal indices.

Design notes:
  - All parameters come from MoneyMapConfig; nothing is hardcoded.
  - year_weights keys are signed offsets from projection_year:
      {-1: 0.50, -2: 0.30, -3: 0.20}  means last year × 0.50, etc.
  - If a year has zero total spend, its weight is redistributed to years with data.
  - Seasonal indices are capped at SEASONAL_CAP to prevent absurd projections for
    low-spend categories with a single anomalous month.
"""
from __future__ import annotations

from typing import TYPE_CHECKING

import numpy as np
import pandas as pd

if TYPE_CHECKING:
    from moneymap.config import MoneyMapConfig, BillConfig, DebtConfig

MONTHS = ["Jan", "Feb", "Mar", "Apr", "May", "Jun",
          "Jul", "Aug", "Sep", "Oct", "Nov", "Dec"]

# Seasonal index cap: prevents extreme projections for sparse categories.
SEASONAL_CAP = 3.0


# ---------------------------------------------------------------------------
# Fixed projection helpers
# ---------------------------------------------------------------------------

def _bill_monthly(bill: "BillConfig") -> list[float]:
    """Return 12 monthly amounts for a BillConfig based on its frequency.

    monthly:   same amount every month
    annual:    amount / 12 (amortized); useful for annual subscriptions
    quarterly: amount in months 3, 6, 9, 12 (end-of-quarter billing)
    """
    if bill.frequency == "annual":
        amortized = round(bill.amount / 12, 4)
        return [amortized] * 12
    elif bill.frequency == "quarterly":
        # Charge falls in the last month of each quarter.
        return [bill.amount if (i + 1) % 3 == 0 else 0.0 for i in range(12)]
    else:
        # monthly or any unrecognised frequency — project flat
        return [bill.amount] * 12


def _debt_monthly(debt: "DebtConfig") -> list[float]:
    """Model a declining-balance debt with monthly APR interest.

    Each month: accrue interest on remaining balance, pay the configured
    payment (or the full remaining balance if smaller), then reduce balance.
    Returns $0 for every month after the balance reaches zero.

    This is intentionally conservative: interest accrues every month, so
    the payoff date naturally extends beyond a zero-interest estimate.
    """
    monthly_rate = debt.apr / 12
    balance = debt.balance
    result: list[float] = []
    for _ in range(12):
        if balance <= 0.0:
            result.append(0.0)
            continue
        interest = balance * monthly_rate
        owed = balance + interest
        payment = min(debt.payment, owed)
        result.append(round(payment, 2))
        # Keep full precision internally to avoid rounding drift across months
        balance = owed - payment
    return result


def _make_fixed_row(payee: str, category: str, monthly: list[float]) -> dict:
    """Assemble one fixed-projection output row."""
    row: dict = {"payee": payee, "category": category}
    for i, m in enumerate(MONTHS):
        row[m] = round(monthly[i], 2)
    annual = sum(monthly)
    row["monthly_avg"] = round(annual / 12, 2)
    row["annual"] = round(annual, 2)
    return row


def project_fixed(
    config: "MoneyMapConfig",
    recurring_df: pd.DataFrame | None,
) -> pd.DataFrame:
    """Build the fixed expense projection for the projection year.

    Sources (in order):
      1. config.bills — user-configured recurring bills.
      2. recurring_df — auto-detected recurring transactions. All rows are
         treated as fixed; the caller is responsible for pre-filtering.
         Expected columns: description, category, amount, year_month (or month).
         is_transfer and is_income columns are excluded if present.
      3. config.debts — each modeled with declining balance and APR interest.

    Returns a DataFrame with columns:
      payee, category, Jan..Dec, monthly_avg, annual
    """
    rows: list[dict] = []

    # 1. Configured bills
    for bill in config.bills:
        rows.append(_make_fixed_row(bill.name, bill.category, _bill_monthly(bill)))

    # 2. Auto-detected recurring fixed expenses.
    #    Skip categories already covered by user-configured bills to avoid
    #    double-counting (e.g., mortgage in config.bills AND in transactions).
    configured_categories = frozenset(bill.category for bill in config.bills)
    if recurring_df is not None and not recurring_df.empty:
        df = recurring_df.copy()
        # Exclude pure transfers and income lines if those flags are present
        if "is_transfer" in df.columns:
            df = df[~df["is_transfer"].fillna(False).astype(bool)]
        if "is_income" in df.columns:
            df = df[~df["is_income"].fillna(False).astype(bool)]

        if not df.empty:
            if "merchant" in df.columns and "monthly_avg" in df.columns:
                # Summary path: one row per merchant, avg already computed.
                for _, row in df.iterrows():
                    avg = float(row["monthly_avg"])
                    category = str(row["category"]) if "category" in df.columns else "Uncategorized"
                    if category in configured_categories:
                        continue  # Skip -- user bill already covers this category
                    rows.append(_make_fixed_row(str(row["merchant"]), category, [round(avg, 2)] * 12))
            else:
                # Raw-transaction path: compute avg monthly per description.
                group_col = "year_month" if "year_month" in df.columns else "month"
                for desc, grp in df.groupby("description"):
                    if group_col in grp.columns:
                        monthly_totals = grp.groupby(group_col)["amount"].sum()
                        avg = float(monthly_totals.mean()) if len(monthly_totals) > 0 else 0.0
                    else:
                        avg = float(grp["amount"].mean()) if not grp.empty else 0.0

                    # Use the most common category for this description
                    category = (
                        str(grp["category"].mode().iloc[0])
                        if not grp.empty and "category" in grp.columns
                        else "Uncategorized"
                    )
                    rows.append(_make_fixed_row(str(desc), category, [round(avg, 2)] * 12))

    # 3. Debt payoffs
    for debt in config.debts:
        rows.append(_make_fixed_row(debt.name, "Debt payment", _debt_monthly(debt)))

    if not rows:
        cols = ["payee", "category"] + MONTHS + ["monthly_avg", "annual"]
        return pd.DataFrame(columns=cols)

    return pd.DataFrame(rows)


# ---------------------------------------------------------------------------
# Variable projection helpers
# ---------------------------------------------------------------------------

def _year_total_col(year: int) -> str:
    return f"{year}_total"


def _get_monthly_cols_for_year(columns: list[str], year: int) -> list[str]:
    """Return column names matching YYYY-MM for a specific year, sorted."""
    prefix = f"{year}-"
    return sorted(c for c in columns if c.startswith(prefix) and len(c) == 7)


def _weighted_annual(
    row: pd.Series,
    projection_year: int,
    year_weights: dict[int, float],
) -> float:
    """Weighted average annual spend from historical year totals.

    year_weights keys are signed offsets from projection_year.  Years that
    have no data (total == 0) have their weight redistributed proportionally
    to years that do have data, preventing new categories from being
    under-projected.
    """
    # Collect (year → actual total) for all weighted years
    year_vals: dict[int, float] = {}
    for offset in year_weights:
        year = projection_year + offset
        col = _year_total_col(year)
        year_vals[year] = max(0.0, float(row.get(col, 0.0) or 0.0))

    active = {yr: val for yr, val in year_vals.items() if val > 0.0}
    if not active:
        return 0.0

    # Invert offset lookup so we can recover weights for active years
    offset_for_year = {projection_year + off: off for off in year_weights}
    raw_weight_total = sum(year_weights[offset_for_year[yr]] for yr in active)
    return sum(
        val * year_weights[offset_for_year[yr]] / raw_weight_total
        for yr, val in active.items()
    )


def _get_seasonal_indices(
    category: str, seasonal_df: pd.DataFrame | None
) -> list[float]:
    """Return 12 monthly seasonal indices capped at SEASONAL_CAP.

    Falls back to flat [1.0] * 12 when the category is absent or seasonal_df
    is None, which produces a uniform distribution across months.
    """
    if seasonal_df is None or seasonal_df.empty:
        return [1.0] * 12
    if category in seasonal_df.index:
        try:
            return [min(float(seasonal_df.loc[category, m]), SEASONAL_CAP) for m in MONTHS]
        except KeyError:
            pass
    return [1.0] * 12


def project_variable(
    monthly_df: pd.DataFrame,
    seasonal_df: pd.DataFrame | None,
    config: "MoneyMapConfig",
    exclude_categories: frozenset[str] | None = None,
) -> pd.DataFrame:
    """Build the variable expense projection.

    Excludes categories already covered by the fixed projection when
    *exclude_categories* is provided -- prevents double-counting.

    monthly_df must have:
      - 'category' as a column or as the DataFrame index.
      - Historical monthly spend columns named 'YYYY-MM' (positive = spending).

    seasonal_df (optional):
      - Category as the index.
      - Columns Jan..Dec with seasonal index values (1.0 = average month).

    Projection formula per category:
      base_annual    = weighted average of historical year totals
                       (weight redistribution for zero-spend years)
      inflated       = base_annual * (1 + inflation_rate)
      scenario_annual = inflated * scenario_multiplier
      monthly        = scenario_annual distributed by seasonal indices

    Returns a DataFrame with columns:
      category,
      {scenario}_Jan .. {scenario}_Dec  (for each scenario),
      {scenario}_monthly_avg, {scenario}_annual
    """
    proj = config.projection
    projection_year = config.projection_year
    year_weights = proj.year_weights
    inflation_rates = proj.inflation
    default_inflation = float(inflation_rates.get("_default", 0.03))
    scenarios = proj.scenarios

    # Normalise: work with category as the index
    df = monthly_df.copy()
    if "category" in df.columns:
        df = df.set_index("category")
    # else assume it's already indexed by category

    # Exclude categories already covered by the fixed layer.
    if exclude_categories:
        df = df[~df.index.isin(exclude_categories)]
        if df.empty:
            # All categories are fixed; return empty variable projection.
            cols = ["category"]
            for scen_name in config.projection.scenarios:
                cols += [f"{scen_name}_{m}" for m in MONTHS]
                cols += [f"{scen_name}_monthly_avg", f"{scen_name}_annual"]
            return pd.DataFrame(columns=cols)

    # Pre-compute annual totals for each weighted year so _weighted_annual can
    # find them by column name without re-scanning monthly columns per row.
    col_list = list(df.columns)
    for offset in year_weights:
        year = projection_year + offset
        year_cols = _get_monthly_cols_for_year(col_list, year)
        total_col = _year_total_col(year)
        if year_cols:
            df[total_col] = df[year_cols].fillna(0.0).clip(lower=0.0).sum(axis=1)
        else:
            df[total_col] = 0.0
    overrides = config.projection.overrides
    volatile_cv = config.projection.volatile_cv_threshold

    rows: list[dict] = []
    for category in df.index:
        cat_str = str(category)
        row = df.loc[category]

        # Check for manual override first -- user pinned this category.
        if cat_str in overrides:
            override_annual = float(overrides[cat_str].get("annual", 0))
            indices = _get_seasonal_indices(cat_str, seasonal_df)
            index_sum = sum(indices) or 12.0
            shares = [idx / index_sum for idx in indices]
            out: dict = {"category": category}
            for scen_name in scenarios:
                # Overrides bypass scenario multipliers -- the user said exactly this amount.
                for i, m in enumerate(MONTHS):
                    out[f"{scen_name}_{m}"] = round(override_annual * shares[i], 2)
                out[f"{scen_name}_monthly_avg"] = round(override_annual / 12, 2)
                out[f"{scen_name}_annual"] = round(override_annual, 2)
            rows.append(out)
            continue

        # Standard projection: weighted average + inflation + scenarios.
        inflation = float(inflation_rates.get(cat_str, default_inflation))
        base_annual = _weighted_annual(row, projection_year, year_weights)

        # Volatile category detection: if year-over-year CV is very high,
        # use median instead of weighted average to avoid outlier distortion.
        total_cols = [c for c in row.index if c.endswith("_total")]
        year_totals = [float(row[c]) for c in total_cols if float(row[c]) > 0]
        if len(year_totals) >= 2:
            import numpy as np
            cv = float(np.std(year_totals) / np.mean(year_totals)) if np.mean(year_totals) > 0 else 0
            if cv > volatile_cv:
                base_annual = float(np.median(year_totals))

        inflated_annual = base_annual * (1.0 + inflation)

        indices = _get_seasonal_indices(cat_str, seasonal_df)
        index_sum = sum(indices) or 12.0
        shares = [idx / index_sum for idx in indices]

        out = {"category": category}
        for scen_name, scen_mult in scenarios.items():
            annual = round(inflated_annual * float(scen_mult), 2)
            for i, m in enumerate(MONTHS):
                out[f"{scen_name}_{m}"] = round(annual * shares[i], 2)
            out[f"{scen_name}_monthly_avg"] = round(annual / 12, 2)
            out[f"{scen_name}_annual"] = annual
        rows.append(out)

    if not rows:
        cols = ["category"]
        for scen_name in scenarios:
            cols += [f"{scen_name}_{m}" for m in MONTHS]
            cols += [f"{scen_name}_monthly_avg", f"{scen_name}_annual"]
        return pd.DataFrame(columns=cols)

    return pd.DataFrame(rows)


# ---------------------------------------------------------------------------
# Convenience wrapper
# ---------------------------------------------------------------------------

def project_all(
    config: "MoneyMapConfig",
    monthly_df: pd.DataFrame,
    seasonal_df: pd.DataFrame | None,
    recurring_df: pd.DataFrame | None,
) -> dict[str, pd.DataFrame]:
    """Run both fixed and variable projections and return them together.

    Returns:
        {'fixed': fixed_df, 'variable': variable_df}
    """
    fixed_df = project_fixed(config, recurring_df)

    # Collect categories covered by the fixed layer so the variable layer
    # does not double-count them.
    fixed_cats: frozenset[str] = frozenset()
    if not fixed_df.empty and "category" in fixed_df.columns:
        fixed_cats = frozenset(fixed_df["category"].dropna().unique())

    variable_df = project_variable(
        monthly_df, seasonal_df, config, exclude_categories=fixed_cats
    )
    return {"fixed": fixed_df, "variable": variable_df}