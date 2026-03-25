"""test_projection.py — Unit tests for projection math.

All tests are purely mathematical — no file I/O.
"""

import pytest
import pandas as pd

from moneymap.projection import project_fixed, project_variable, MONTHS
from moneymap.config import (
    MoneyMapConfig,
    AccountConfig,
    BillConfig,
    DebtConfig,
    ProjectionConfig,
)


# ---------------------------------------------------------------------------
# Fixtures
# ---------------------------------------------------------------------------

@pytest.fixture
def minimal_config():
    return MoneyMapConfig(
        household='Test',
        income=100000,
        transactions=[AccountConfig(file='dummy.csv')],
        projection_year=2026,
        bills=[],
        debts=[],
        projection=ProjectionConfig(
            year_weights={-1: 1.0},
            inflation={'_default': 0.0},
            scenarios={'conservative': 1.10, 'expected': 1.00, 'lean': 0.90},
        ),
    )


def _monthly_df_flat(category: str, value: float, year: int = 2025) -> pd.DataFrame:
    """Build a one-row monthly_df with 'category' as a column and 12 monthly cols."""
    cols = {f"{year}-{m:02d}": value for m in range(1, 13)}
    cols['category'] = category
    return pd.DataFrame([cols])


# ---------------------------------------------------------------------------
# Tests
# ---------------------------------------------------------------------------

def test_project_fixed_simple_bill(minimal_config):
    """A single monthly bill of $100 should produce flat $100 every month."""
    cfg = minimal_config
    cfg.bills = [BillConfig(name='Rent', amount=100.0, category='Housing', frequency='monthly')]

    df = project_fixed(cfg, None)

    assert len(df) == 1
    row = df.iloc[0]
    for m in MONTHS:
        assert row[m] == 100.00, f"Expected 100.00 for month {m}, got {row[m]}"
    assert row['monthly_avg'] == 100.00
    assert row['annual'] == 1200.00


def test_project_fixed_debt_pays_off(minimal_config):
    """Debt of $1000 at 24% APR with $200/mo payment should pay off well within 12 months.

    Month 1: interest = 1000 * 0.02 = 20, owed = 1020, payment = 200, balance = 820.
    At $200/mo against a $1000 balance, payoff occurs around month 6.
    """
    cfg = minimal_config
    cfg.debts = [DebtConfig(name='Card', balance=1000.0, apr=0.24, payment=200.0)]

    df = project_fixed(cfg, None)

    assert len(df) == 1
    row = df.iloc[0]
    monthly_payments = [row[m] for m in MONTHS]

    # First month must be a positive payment
    assert monthly_payments[0] > 0.0

    # No month should go negative
    assert all(p >= 0.0 for p in monthly_payments), \
        f"Negative payment found: {monthly_payments}"

    # Total paid must be less than 1100 (debt pays off, not 12 full $200 payments)
    total = sum(monthly_payments)
    assert total < 1100.0, f"Expected payoff well before 12 months; total={total}"

    # At least one month must be $0 (debt is paid off)
    assert any(p == 0.0 for p in monthly_payments), \
        f"Expected at least one $0 month after payoff; payments={monthly_payments}"


def test_project_variable_flat_no_inflation(minimal_config):
    """Flat $100/mo over 2025 with zero inflation and 1.0 multiplier → $1200 expected_annual."""
    monthly_df = _monthly_df_flat('Food/groceries', 100.0, year=2025)

    result = project_variable(monthly_df, None, minimal_config)

    assert len(result) == 1
    row = result.iloc[0]
    # expected scenario multiplier is 1.00, inflation is 0.0, so annual == 1200
    assert row['expected_annual'] == 1200.00, \
        f"expected_annual={row['expected_annual']}, want 1200.00"


def test_scenario_multipliers_ordering(minimal_config):
    """Conservative > expected > lean for any positive-spend category."""
    monthly_df = _monthly_df_flat('Food/groceries', 100.0, year=2025)

    result = project_variable(monthly_df, None, minimal_config)

    assert len(result) == 1
    row = result.iloc[0]
    assert row['conservative_annual'] > row['expected_annual'] > row['lean_annual'], (
        f"Ordering violated: conservative={row['conservative_annual']}, "
        f"expected={row['expected_annual']}, lean={row['lean_annual']}"
    )


def test_zero_spend_no_nan(minimal_config):
    """A category with all-zero monthly spend should appear in the output with no NaN values."""
    monthly_df = _monthly_df_flat('Misc', 0.0, year=2025)

    result = project_variable(monthly_df, None, minimal_config)

    # Row must be present
    assert len(result) == 1, "Zero-spend category must still appear in output"

    numeric = result.select_dtypes(include='number')
    assert not numeric.isna().any().any(), \
        f"NaN found in zero-spend row:\n{result.to_string()}"
