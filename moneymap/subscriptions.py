"""
subscriptions.py — Subscription detection and audit.

Identifies likely subscription services from recurring expense data,
applies quality flags, and estimates cancellation savings.

No hardcoded PII; all cost/frequency logic is derived from transaction
history passed in by the caller.
"""

from __future__ import annotations

import numpy as np
import pandas as pd


# ---------------------------------------------------------------------------
# Thresholds
# ---------------------------------------------------------------------------

# A recurring charge above this monthly amount is not considered a subscription
# (probably a rent/mortgage or professional service retainer).
_MAX_SUB_MONTHLY = 300.0

# Annual cost above which a subscription is flagged 'high_cost'
_HIGH_COST_ANNUAL = 500.0

# Recent-period price increase: if avg of last 3 months is this much higher
# than prior-period avg, flag 'price_increase'.
_PRICE_INCREASE_RATIO = 1.10

# Gap before flagging 'possibly_cancelled' (months with no charge)
_CANCELLED_GAP_MONTHS = 2


# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------

def _recent_months(year_month_series: pd.Series, n: int) -> list[str]:
    """Return the N most-recent YYYY-MM values in the series."""
    return sorted(year_month_series.unique())[-n:]


def _ym_gap(ym_last: str, ym_ref: str) -> int:
    """
    Calendar months between ym_last and ym_ref (positive = ym_ref is later).
    Both arguments are YYYY-MM strings.
    """
    y0, m0 = int(ym_last[:4]), int(ym_last[5:7])
    y1, m1 = int(ym_ref[:4]), int(ym_ref[5:7])
    return (y1 - y0) * 12 + (m1 - m0)


# ---------------------------------------------------------------------------
# 1. Detect subscriptions
# ---------------------------------------------------------------------------

def detect_subscriptions(
    recurring_df: pd.DataFrame,
    df: pd.DataFrame,
    max_monthly: float = _MAX_SUB_MONTHLY,
) -> pd.DataFrame:
    """
    Identify likely subscriptions from the recurring expense inventory.

    A subscription candidate must meet all three criteria:
    1. Classification is ``Fixed`` or ``Regular`` (from ``detect_recurring``).
    2. ``monthly_avg`` is below ``max_monthly`` (default $300).
    3. ``cv`` (coefficient of variation) is below 0.50 — consistent billing
       excludes irregular service fees that happen to recur.

    Additional metadata (first_seen, last_seen, months_active) is copied
    directly from the recurring DataFrame.  Billing frequency is inferred
    from the mean days between charges in the raw transaction data.

    Parameters
    ----------
    recurring_df : DataFrame returned by ``analysis.detect_recurring``.
    df           : raw transaction DataFrame (standard moneymap schema),
                   used to infer billing frequency.
    max_monthly  : upper monthly cost bound; charges above this are excluded.

    Returns
    -------
    DataFrame with columns: service_name, monthly_cost, annual_cost,
    billing_frequency, first_seen, last_seen, months_active.
    """
    if recurring_df.empty:
        return pd.DataFrame(
            columns=["service_name", "monthly_cost", "annual_cost",
                     "billing_frequency", "first_seen", "last_seen", "months_active"]
        )

    # Filter to subscription-shaped recurring charges
    mask = (
        recurring_df["classification"].isin(["Fixed", "Regular"])
        & (recurring_df["monthly_avg"] < max_monthly)
        & (recurring_df["cv"] < 0.50)
    )
    candidates = recurring_df[mask].copy()

    if candidates.empty:
        return pd.DataFrame(
            columns=["service_name", "monthly_cost", "annual_cost",
                     "billing_frequency", "first_seen", "last_seen", "months_active"]
        )

    # Infer billing frequency from raw transactions for each candidate
    sub_rows = []
    for _, row in candidates.iterrows():
        merchant = row["merchant"]
        txns = df[df["description"] == merchant].sort_values("date")

        if len(txns) >= 2:
            dates = pd.to_datetime(txns["date"])
            gaps = dates.diff().dt.days.dropna()
            mean_gap = float(gaps.mean())

            if mean_gap <= 10:
                freq = "weekly"
            elif mean_gap <= 20:
                freq = "biweekly"
            elif mean_gap <= 40:
                freq = "monthly"
            elif mean_gap <= 100:
                freq = "bimonthly"
            else:
                freq = "annual"
        else:
            freq = "monthly"  # default when history is thin

        sub_rows.append({
            "service_name": merchant,
            "monthly_cost": row["monthly_avg"],
            "annual_cost": round(row["monthly_avg"] * 12, 2),
            "billing_frequency": freq,
            "first_seen": row["first_seen"],
            "last_seen": row["last_seen"],
            "months_active": row["months_active"],
        })

    return pd.DataFrame(sub_rows).sort_values("annual_cost", ascending=False).reset_index(drop=True)


# ---------------------------------------------------------------------------
# 2. Audit subscriptions
# ---------------------------------------------------------------------------

def audit_subscriptions(
    subs_df: pd.DataFrame,
    df: pd.DataFrame | None = None,
) -> pd.DataFrame:
    """
    Add quality-review flags to a subscription inventory.

    Flags (stored as a pipe-separated string in the ``flags`` column):

    - ``high_cost``           : annual_cost > $500
    - ``price_increase``      : avg of most-recent 3 months of charges is 10%+
                                above the prior-period avg (requires ``df``).
    - ``possibly_cancelled``  : no charge in the last 2 months of the data
                                window (requires ``df``).
    - ``duplicate_service``   : two or more subscriptions share the same
                                ``category`` column (if present).

    Parameters
    ----------
    subs_df : DataFrame returned by ``detect_subscriptions``.
    df      : raw transaction DataFrame for price-increase and cancellation
              checks.  When omitted those two checks are skipped.

    Returns
    -------
    Input DataFrame with an additional ``flags`` column.
    """
    if subs_df.empty:
        result = subs_df.copy()
        result["flags"] = ""
        return result

    result = subs_df.copy()
    result["flags"] = ""

    # ── high_cost ─────────────────────────────────────────────────────────
    result.loc[result["annual_cost"] > _HIGH_COST_ANNUAL, "flags"] = (
        result.loc[result["annual_cost"] > _HIGH_COST_ANNUAL, "flags"]
        .apply(lambda f: _add_flag(f, "high_cost"))
    )

    # ── price_increase / possibly_cancelled ───────────────────────────────
    if df is not None and not df.empty:
        # Build monthly charge summary per merchant
        expenses = df[df["amount"] > 0].copy()
        monthly = (
            expenses.groupby(["description", "year_month"])["amount"]
            .sum()
            .reset_index()
        )
        data_max_ym = expenses["year_month"].max()

        for idx, row in result.iterrows():
            merchant = row["service_name"]
            m_data = monthly[monthly["description"] == merchant].sort_values("year_month")

            if m_data.empty:
                continue

            last_seen = m_data["year_month"].max()
            gap = _ym_gap(last_seen, data_max_ym)
            if gap >= _CANCELLED_GAP_MONTHS:
                result.at[idx, "flags"] = _add_flag(result.at[idx, "flags"], "possibly_cancelled")

            # Price increase: need at least 6 months of data
            if len(m_data) >= 6:
                recent_3 = m_data.tail(3)["amount"].mean()
                prior_n = m_data.iloc[:-3]["amount"].mean()
                if prior_n > 0 and recent_3 > prior_n * _PRICE_INCREASE_RATIO:
                    result.at[idx, "flags"] = _add_flag(result.at[idx, "flags"], "price_increase")

    # ── duplicate_service ─────────────────────────────────────────────────
    # Detect duplicates using the category column if available; otherwise
    # fall back to the merchant_key prefix shared across names.
    if "category" in result.columns:
        cat_counts = result["category"].value_counts()
        dup_cats = cat_counts[cat_counts > 1].index
        dup_mask = result["category"].isin(dup_cats)
        result.loc[dup_mask, "flags"] = result.loc[dup_mask, "flags"].apply(
            lambda f: _add_flag(f, "duplicate_service")
        )

    return result


def _add_flag(existing: str, new_flag: str) -> str:
    """Append ``new_flag`` to a pipe-separated flag string if not already present."""
    flags = set(existing.split("|")) if existing else set()
    flags.discard("")
    flags.add(new_flag)
    return "|".join(sorted(flags))


# ---------------------------------------------------------------------------
# 3. Subscription savings estimate
# ---------------------------------------------------------------------------

def subscription_savings(audit_df: pd.DataFrame) -> dict:
    """
    Estimate potential annual savings from cancelling flagged subscriptions.

    Savings are computed per flag type and in aggregate.  Only services with
    at least one flag are included.  ``possibly_cancelled`` services are not
    counted in savings (they may already be gone); they are reported
    separately as 'already_inactive_annual'.

    Parameters
    ----------
    audit_df : DataFrame returned by ``audit_subscriptions``.

    Returns
    -------
    dict with keys:
        total_flagged_annual      : sum of annual costs for all flagged subs
        high_cost_annual          : annual cost of high_cost services
        price_increase_annual     : annual cost of price_increase services
        duplicate_service_annual  : annual cost of duplicate_service services
        possibly_cancelled_annual : annual cost of possibly_cancelled services
        flagged_count             : number of flagged subscriptions
        total_subscriptions       : total number of subscriptions audited
    """
    if audit_df.empty:
        return {
            "total_flagged_annual": 0.0,
            "high_cost_annual": 0.0,
            "price_increase_annual": 0.0,
            "duplicate_service_annual": 0.0,
            "possibly_cancelled_annual": 0.0,
            "flagged_count": 0,
            "total_subscriptions": 0,
        }

    def _has_flag(flags_str: str, flag: str) -> bool:
        return flag in (flags_str or "").split("|")

    result = audit_df.copy()

    has_any_flag = result["flags"].fillna("").str.len() > 0
    flagged = result[has_any_flag]
    possibly_cancelled = result[result["flags"].apply(lambda f: _has_flag(f, "possibly_cancelled"))]

    # Flagged services minus those already inactive (can't save what you don't pay)
    actionable = flagged[~flagged["flags"].apply(lambda f: _has_flag(f, "possibly_cancelled"))]

    def _flag_sum(flag: str) -> float:
        subset = result[result["flags"].apply(lambda f: _has_flag(f, flag))]
        return round(float(subset["annual_cost"].sum()), 2)

    return {
        "total_flagged_annual": round(float(actionable["annual_cost"].sum()), 2),
        "high_cost_annual": _flag_sum("high_cost"),
        "price_increase_annual": _flag_sum("price_increase"),
        "duplicate_service_annual": _flag_sum("duplicate_service"),
        "possibly_cancelled_annual": round(float(possibly_cancelled["annual_cost"].sum()), 2),
        "flagged_count": int(has_any_flag.sum()),
        "total_subscriptions": len(result),
    }
