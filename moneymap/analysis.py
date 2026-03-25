"""
analysis.py — Spending analysis functions operating on a cleaned, categorized DataFrame.

All functions accept DataFrames matching the standard moneymap schema and return DataFrames.
No hardcoded PII; all thresholds are parameters with documented defaults.
"""

from __future__ import annotations

import numpy as np
import pandas as pd


# ---------------------------------------------------------------------------
# Constants / thresholds (callers may override via keyword args)
# ---------------------------------------------------------------------------

_SEASONAL_INDEX_CAP = 3.0       # per-month index capped to prevent absurd projections
_HIGHLY_SEASONAL_THRESHOLD = 2.0
_MODERATELY_SEASONAL_THRESHOLD = 1.5

_LARGE_TXN_THRESHOLD = 2_000.0  # dollars; transactions above this get flagged
_SWING_MULTIPLE = 3.0           # month > N× category monthly avg → flagged

_CV_FIXED = 0.40                # coefficient-of-variation ceiling for "Fixed"
_MONTHS_FIXED = 10.0            # annualised months/year floor for "Fixed"
_MONTHS_REGULAR = 6.0
_MONTHS_OCCASIONAL = 3.0
_MIN_SPAN_MONTHS = 6            # merchant must span this many calendar months
_MIN_FIXED_SPAN = 12


# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------

def _expense_rows(df: pd.DataFrame) -> pd.DataFrame:
    """Return non-income, non-transfer expense rows."""
    mask = pd.Series(True, index=df.index)
    if "is_income" in df.columns:
        mask &= ~df["is_income"].fillna(False)
    if "is_transfer" in df.columns:
        mask &= ~df["is_transfer"].fillna(False)
    return df[mask & (df["amount"] > 0)].copy()


def _cat_col(df: pd.DataFrame) -> str:
    """Return the best category column name available.

    Prefers 'budget_category' (taxonomy-mapped) over 'category' (raw source app).
    Falls back to 'category' for backward compatibility with DataFrames that
    haven't been through the categorization pipeline.
    """
    if "budget_category" in df.columns:
        return "budget_category"
    return "category"


def _months_between(ym_min: str, ym_max: str) -> int:
    """Calendar months from ym_min to ym_max inclusive (YYYY-MM format)."""
    y0, m0 = int(ym_min[:4]), int(ym_min[5:7])
    y1, m1 = int(ym_max[:4]), int(ym_max[5:7])
    return (y1 - y0) * 12 + (m1 - m0) + 1


def _first_significant_word(text: str) -> str:
    """
    Return the first 'significant' token from a merchant description.
    Skips common noise prefixes (single letters, pure digits, short prepositions).
    Used to group description variants of the same merchant.
    """
    _SKIP = {"the", "a", "an", "at", "to", "of", "in", "on", "and", "or"}
    for token in str(text).lower().split():
        stripped = token.strip("*#./\\-_,")
        if len(stripped) >= 3 and stripped not in _SKIP and not stripped.isdigit():
            return stripped
    return str(text).lower().split()[0] if text else ""


# ---------------------------------------------------------------------------
# 1. Monthly spend pivot
# ---------------------------------------------------------------------------

def monthly_spend(df: pd.DataFrame) -> pd.DataFrame:
    """
    Build a pivot table of net spending by category and calendar month.

    Rows:     spending category (from ``category`` column)
    Columns:  year-month strings (YYYY-MM) covering the full observed range,
              plus annual totals as ``<year>_total`` columns.

    Negative amounts (refunds/credits) reduce net spend for that category.
    Income and transfer rows are excluded.

    Parameters
    ----------
    df : DataFrame matching the standard moneymap schema.

    Returns
    -------
    DataFrame with category as index, month + total columns as values.
    """
    expenses = _expense_rows(df)

    if expenses.empty:
        return pd.DataFrame()

    cat = _cat_col(expenses)
    pivot = (
        expenses.groupby([cat, "year_month"])["amount"]
        .sum()
        .unstack(fill_value=0.0)
    )
    pivot.index.name = "category"

    # Fill any month gaps so the range is contiguous
    ym_min = expenses["year_month"].min()
    ym_max = expenses["year_month"].max()
    all_months = pd.period_range(ym_min, ym_max, freq="M").astype(str).tolist()
    pivot = pivot.reindex(columns=all_months, fill_value=0.0)

    # Annual totals
    years = sorted({ym[:4] for ym in all_months})
    for yr in years:
        yr_cols = [c for c in pivot.columns if c.startswith(yr)]
        pivot[f"{yr}_total"] = pivot[yr_cols].sum(axis=1)

    return pivot


# ---------------------------------------------------------------------------
# 2. Seasonal patterns
# ---------------------------------------------------------------------------

def seasonal_patterns(monthly_df: pd.DataFrame) -> pd.DataFrame:
    """
    Compute monthly seasonal indices for each spending category.

    For each category the index for calendar month M is:
        (average spend in month M across all years) / (overall monthly average)

    Indices are capped at 3.0 to prevent low-volume categories from producing
    absurd projection multipliers when a single large charge skews one month.

    Requires at least 12 calendar-month observations per category to be included.

    Parameters
    ----------
    monthly_df : pivot DataFrame returned by ``monthly_spend``.

    Returns
    -------
    DataFrame with one row per category and columns:
        category, Jan..Dec (index values), amplitude, peak_month,
        trough_month, classification.
    """
    # Identify month columns: YYYY-MM pattern, not annual totals
    month_cols = [c for c in monthly_df.columns if len(c) == 7 and c[4] == "-"]

    records = []

    for cat, row in monthly_df.iterrows():
        # Group month columns by calendar month (1-12)
        cal_avgs: dict[int, float] = {}
        for col in month_cols:
            cal_month = int(col[5:7])
            cal_avgs.setdefault(cal_month, [])
            cal_avgs[cal_month].append(row[col])  # type: ignore[index]

        # Require data across at least 12 distinct calendar months
        non_empty = [m for m, vals in cal_avgs.items() if any(v != 0 for v in vals)]
        if len(non_empty) < 12:
            continue

        # Average per calendar month
        avg_by_cal: dict[int, float] = {m: float(np.mean(v)) for m, v in cal_avgs.items()}

        # Pad any missing calendar months with 0
        for m in range(1, 13):
            avg_by_cal.setdefault(m, 0.0)

        overall_avg = float(np.mean(list(avg_by_cal.values())))
        if overall_avg <= 0:
            continue

        indices: dict[int, float] = {}
        for m in range(1, 13):
            raw_idx = avg_by_cal[m] / overall_avg
            indices[m] = round(min(raw_idx, _SEASONAL_INDEX_CAP), 3)

        peak_month = max(indices, key=lambda m: indices[m])
        trough_month = min(indices, key=lambda m: indices[m])
        amplitude = indices[peak_month] - indices[trough_month]

        if indices[peak_month] > _HIGHLY_SEASONAL_THRESHOLD:
            classification = "Highly seasonal"
        elif amplitude > (_MODERATELY_SEASONAL_THRESHOLD - 1.0):
            # amplitude > 0.5 when peak > 1.5 of the mean
            classification = "Moderately seasonal"
        else:
            classification = "Stable"

        month_names = [
            "Jan", "Feb", "Mar", "Apr", "May", "Jun",
            "Jul", "Aug", "Sep", "Oct", "Nov", "Dec",
        ]

        record: dict = {"category": cat}
        for i, name in enumerate(month_names, start=1):
            record[name] = indices.get(i, 0.0)
        record.update({
            "amplitude": round(amplitude, 3),
            "peak_month": month_names[peak_month - 1],
            "trough_month": month_names[trough_month - 1],
            "classification": classification,
        })
        records.append(record)

    return pd.DataFrame(records).sort_values("amplitude", ascending=False).reset_index(drop=True)


# ---------------------------------------------------------------------------
# 3. Detect recurring expenses
# ---------------------------------------------------------------------------

def detect_recurring(df: pd.DataFrame) -> pd.DataFrame:
    """
    Identify recurring merchants and classify their billing regularity.

    Groups transactions by ``description`` and computes:
    - months_active: distinct year-months where the merchant appeared
    - months_per_year: annualised rate within the merchant's active span
    - cv: coefficient of variation of per-month amounts (stability proxy)
    - avg_monthly / annual_est: cost estimates

    Classifications (mutually exclusive, tested in order):
    - ``Fixed``: 10+ months/year AND CV < 0.40 AND ≥12-month span
    - ``Regular``: 6+ months/year AND ≥6-month span
    - ``Occasional``: 3+ months active total

    Merchants with fewer than 3 active months or a calendar span shorter
    than 6 months are excluded.

    Parameters
    ----------
    df : DataFrame matching the standard moneymap schema.

    Returns
    -------
    DataFrame with columns: merchant, monthly_avg, annual_est, months_active,
    months_per_year, cv, classification, first_seen, last_seen.
    """
    expenses = _expense_rows(df)
    if expenses.empty:
        return pd.DataFrame()

    # Build a lookup: description -> most common budget category
    cat = _cat_col(expenses)
    desc_cat = (
        expenses.groupby("description")[cat]
        .agg(lambda x: x.mode().iloc[0] if len(x.mode()) > 0 else "Uncategorized")
        .to_dict()
    )

    # Per-merchant, per-month aggregates
    monthly = (
        expenses.groupby(["description", "year_month"])
        .agg(
            monthly_amount=("amount", "sum"),
            last_date=("date", "max"),
        )
        .reset_index()
    )

    records = []
    for desc, grp in monthly.groupby("description"):
        months_active = len(grp)
        ym_min = grp["year_month"].min()
        ym_max = grp["year_month"].max()
        span_months = _months_between(ym_min, ym_max)

        if span_months < _MIN_SPAN_MONTHS:
            continue

        span_years = span_months / 12.0
        months_per_year = months_active / span_years

        if months_per_year < _MONTHS_OCCASIONAL:
            continue

        total = float(grp["monthly_amount"].sum())
        avg_monthly = total / months_active

        # Skip net-credit merchants (refund-only rows)
        if avg_monthly <= 0:
            continue

        if months_active > 1:
            cv_val = float(grp["monthly_amount"].std() / grp["monthly_amount"].mean())
            if np.isnan(cv_val):
                cv_val = 0.0
        else:
            cv_val = 0.0

        # Classification
        if (
            months_per_year >= _MONTHS_FIXED
            and months_active >= 10
            and cv_val < _CV_FIXED
            and span_months >= _MIN_FIXED_SPAN
        ):
            classification = "Fixed"
        elif months_per_year >= _MONTHS_REGULAR and months_active >= 6:
            classification = "Regular"
        elif months_active >= 3:
            classification = "Occasional"
        else:
            continue

        records.append({
            "merchant": desc,
            "merchant_key": _first_significant_word(str(desc)),
            "category": desc_cat.get(desc, "Uncategorized"),
            "monthly_avg": round(avg_monthly, 2),
            "annual_est": round(avg_monthly * 12, 2),
            "months_active": months_active,
            "months_per_year": round(months_per_year, 1),
            "cv": round(cv_val, 3),
            "classification": classification,
            "first_seen": ym_min,
            "last_seen": ym_max,
        })

    result = pd.DataFrame(records)
    if result.empty:
        return result
    return result.sort_values("annual_est", ascending=False).reset_index(drop=True)


# ---------------------------------------------------------------------------
# 4. Detect anomalies
# ---------------------------------------------------------------------------

def detect_anomalies(
    df: pd.DataFrame,
    large_threshold: float = _LARGE_TXN_THRESHOLD,
    swing_multiple: float = _SWING_MULTIPLE,
) -> pd.DataFrame:
    """
    Flag transactions and patterns warranting manual review before projection.

    Three anomaly types are detected:

    1. ``large_transaction``: any single expense above ``large_threshold``
       (default $2,000).

    2. ``new_merchant``: merchants that appeared for the first time in the
       most recent data year — could be new subscriptions or one-offs that
       should not drive baseline projections.

    3. ``monthly_swing``: any (category, year_month) where total spend
       exceeded ``swing_multiple`` × that category's average monthly spend.

    Parameters
    ----------
    df : DataFrame matching the standard moneymap schema.
    large_threshold : dollar amount above which a transaction is flagged.
    swing_multiple : multiplier above category monthly average for swing flag.

    Returns
    -------
    DataFrame with columns: date, description, amount, category,
    anomaly_type, detail.
    """
    expenses = _expense_rows(df)
    if expenses.empty:
        return pd.DataFrame()

    rows: list[dict] = []

    # ── A: Large single transactions ──────────────────────────────────────
    large = expenses[expenses["amount"] > large_threshold]
    for _, r in large.iterrows():
        rows.append({
            "date": r["date"],
            "description": r["description"],
            "amount": r["amount"],
            "category": r.get("budget_category", r.get("category", "Uncategorized")),
            "anomaly_type": "large_transaction",
            "detail": f"Amount ${r['amount']:,.0f} exceeds threshold ${large_threshold:,.0f}",
        })

    # ── B: New merchants (only in most recent year) ────────────────────────
    if "year" in expenses.columns:
        most_recent_year = int(expenses["year"].max())
        merchant_years = expenses.groupby("description")["year"].agg(
            min_year="min", max_year="max"
        )
        new_merchants = merchant_years[
            (merchant_years["min_year"] == most_recent_year)
            & (merchant_years["max_year"] == most_recent_year)
        ].index

        new_txns = expenses[
            expenses["description"].isin(new_merchants)
            & (expenses["year"] == most_recent_year)
        ]
        for _, r in new_txns.iterrows():
            rows.append({
                "date": r["date"],
                "description": r["description"],
                "amount": r["amount"],
                "category": r.get("budget_category", r.get("category", "Uncategorized")),
                "anomaly_type": "new_merchant",
                "detail": f"First (and only) year seen: {most_recent_year}",
            })

    # ── C: Monthly spending swings ────────────────────────────────────────
    cat = _cat_col(expenses)
    cat_month = (
        expenses.groupby([cat, "year_month"])["amount"]
        .sum()
        .reset_index()
        .rename(columns={"amount": "month_total", cat: "category"})
    )
    cat_avg = (
        cat_month.groupby("category")["month_total"]
        .mean()
        .rename("cat_monthly_avg")
    )
    cat_month = cat_month.join(cat_avg, on="category")
    swings = cat_month[
        cat_month["cat_monthly_avg"] > 0
        & (cat_month["month_total"] > swing_multiple * cat_month["cat_monthly_avg"])
    ]

    for _, r in swings.iterrows():
        ratio = r["month_total"] / r["cat_monthly_avg"]
        # Emit a representative row for the swing month — use the largest single
        # transaction in that category/month as the anchor.
        anchor = expenses[
            (expenses[_cat_col(expenses)] == r["category"])
            & (expenses["year_month"] == r["year_month"])
        ].nlargest(1, "amount")
        if anchor.empty:
            continue
        ar = anchor.iloc[0]
        rows.append({
            "date": ar["date"],
            "description": ar["description"],
            "amount": r["month_total"],       # month total, not single txn
            "category": r["category"],
            "anomaly_type": "monthly_swing",
            "detail": (
                f"{r['year_month']} total ${r['month_total']:,.0f} is "
                f"{ratio:.1f}× category monthly avg ${r['cat_monthly_avg']:,.0f}"
            ),
        })

    if not rows:
        return pd.DataFrame(columns=["date", "description", "amount", "category",
                                     "anomaly_type", "detail"])

    result = pd.DataFrame(rows)
    return result.sort_values(["anomaly_type", "amount"], ascending=[True, False]).reset_index(drop=True)


# ---------------------------------------------------------------------------
# 5. Year-over-year summary
# ---------------------------------------------------------------------------

def year_over_year(monthly_df: pd.DataFrame) -> pd.DataFrame:
    """
    Compute annual totals and year-over-year growth rate per category.

    Reads the ``<year>_total`` columns produced by ``monthly_spend``.
    Growth rate is expressed as a fraction (0.10 = 10 % growth) relative to
    the previous year.  Categories with zero spend in the base year show
    ``growth_rate = None``.

    Parameters
    ----------
    monthly_df : pivot DataFrame returned by ``monthly_spend``.

    Returns
    -------
    DataFrame with columns: category, plus one column per year (annual total),
    growth_rate (most-recent vs prior year), direction ('up'/'down'/'flat'/'new').
    """
    total_cols = [c for c in monthly_df.columns if c.endswith("_total")]
    if not total_cols:
        return pd.DataFrame()

    # Sort years ascending
    total_cols = sorted(total_cols)
    years = [int(c.replace("_total", "")) for c in total_cols]

    result = monthly_df[total_cols].copy()
    result.index.name = "category"
    result = result.reset_index()
    result.columns = ["category"] + [str(y) for y in years]

    if len(years) >= 2:
        prev_yr = str(years[-2])
        curr_yr = str(years[-1])

        def _growth(row: pd.Series) -> float | None:
            base = row[prev_yr]
            curr = row[curr_yr]
            if base == 0:
                return None
            return round((curr - base) / abs(base), 4)

        def _direction(row: pd.Series) -> str:
            g = _growth(row)
            if g is None:
                return "new"
            if g > 0.01:
                return "up"
            if g < -0.01:
                return "down"
            return "flat"

        result["growth_rate"] = result.apply(_growth, axis=1)
        result["direction"] = result.apply(_direction, axis=1)
    else:
        result["growth_rate"] = None
        result["direction"] = "flat"

    return result.sort_values(str(years[-1]), ascending=False).reset_index(drop=True)
