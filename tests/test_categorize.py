"""Unit tests for moneymap.categorize."""

import pytest

from moneymap.categorize import compile_rules, categorize_transaction, normalize_description
from moneymap.config import load_category_rules


# ---------------------------------------------------------------------------
# Module-level fixture — load and compile rules once for the entire session.
# ---------------------------------------------------------------------------


@pytest.fixture(scope="module")
def rules():
    """Compiled rules from the bundled defaults; loaded once per test session."""
    raw = load_category_rules()
    return compile_rules(raw)


# ---------------------------------------------------------------------------
# normalize_description
# ---------------------------------------------------------------------------


def test_normalize_strips_pos_prefix():
    assert normalize_description("POS WITHDRAWAL - SAFEWAY #123") == "SAFEWAY #123"


def test_normalize_strips_external_prefix():
    assert normalize_description("EXTERNAL WITHDRAWAL - DOORDASH") == "DOORDASH"


def test_normalize_strips_iat_prefix():
    assert normalize_description("IAT WITHDRAWAL - NETFLIX.COM") == "NETFLIX.COM"


def test_normalize_strips_pending_prefix():
    assert normalize_description("PENDING - STARBUCKS") == "STARBUCKS"


# ---------------------------------------------------------------------------
# categorize_transaction — known merchants
# ---------------------------------------------------------------------------


def test_known_merchant_safeway(rules):
    assert categorize_transaction("SAFEWAY #405", "Uncategorized", rules) == "Food/groceries"


def test_known_merchant_netflix(rules):
    assert categorize_transaction("NETFLIX.COM", "Uncategorized", rules) == "Subscriptions"


def test_known_merchant_shell(rules):
    assert categorize_transaction("SHELL SERVICE STATION", "Uncategorized", rules) == "Fuel/parking/tolls"


def test_known_merchant_doordash(rules):
    assert categorize_transaction("DOORDASH*ORDERS", "Uncategorized", rules) == "Dining/take out"


def test_known_merchant_atm(rules):
    assert categorize_transaction("ATM WITHDRAWAL 1234", "Uncategorized", rules) == "Cash/ATM"


# ---------------------------------------------------------------------------
# categorize_transaction — fallthrough and pass-through
# ---------------------------------------------------------------------------


def test_unknown_merchant_falls_through(rules):
    assert categorize_transaction("XYZZY MYSTERY SHOP", "Uncategorized", rules) == "Uncategorized"


def test_existing_nongeneric_category_preserved(rules):
    # Non-generic category is returned unchanged regardless of description.
    assert categorize_transaction("SAFEWAY", "Food/groceries", rules) == "Food/groceries"
    assert categorize_transaction("WHATEVER MERCHANT", "Medical/dental copays", rules) == "Medical/dental copays"


# ---------------------------------------------------------------------------
# compile_rules
# ---------------------------------------------------------------------------


def test_compile_rules_empty_list():
    assert compile_rules([]) == []


def test_compile_rules_skips_invalid_pattern():
    rules_data = [
        {"pattern": "SAFEWAY", "category": "Food/groceries"},
        {"pattern": "[invalid", "category": "X"},
    ]
    with pytest.warns(UserWarning):
        result = compile_rules(rules_data)

    assert len(result) == 1
    # Verify the surviving rule is the valid one.
    assert result[0].category == "Food/groceries"
