"""config.py — MoneyMap configuration loader.

Reads a user-supplied YAML config file and validates it into typed dataclasses.
Household-specific data lives in YAML; this module never contains PII.

Override order for auxiliary data files (taxonomy, rules, mappings):
  1. working_dir/<name>  — user override
  2. moneymap/defaults/<name> — package defaults
"""

from __future__ import annotations

import datetime
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

import yaml


# ---------------------------------------------------------------------------
# Dataclasses
# ---------------------------------------------------------------------------

@dataclass
class AccountConfig:
    """One transaction data source (CSV file)."""
    file: str
    format: str = "generic"
    column_map: dict[str, str] | None = None
    amount_sign: str | None = None  # 'positive_is_debit' | 'positive_is_credit'


@dataclass
class BillConfig:
    """A recurring fixed bill line item."""
    name: str
    amount: float
    category: str = "Uncategorized"
    frequency: str = "monthly"  # monthly | annual | quarterly


@dataclass
class DebtConfig:
    """A debt account for payoff projection."""
    name: str
    balance: float
    apr: float
    payment: float
    min_payment: float | None = None


@dataclass
class ProjectionConfig:
    """Controls how next-year budget projections are calculated."""
    # Weights for years relative to the projection year (e.g. -1 = last year).
    # Must sum to 1.0; validated on load.
    year_weights: dict[int, float] = field(
        default_factory=lambda: {-2: 0.20, -1: 0.30, 0: 0.50}
    )
    # Per-category inflation multipliers applied to the weighted baseline.
    inflation: dict[str, float] = field(
        default_factory=lambda: {
            "Food/groceries": 0.04,
            "Utilities (electric/gas/water/security)": 0.05,
            "Fuel/parking/tolls": 0.03,
            "Medical/dental premiums": 0.06,
            "Medical/dental copays": 0.04,
            "Prescriptions/OTC": 0.04,
            "Subscriptions": 0.05,
            "Dining/take out": 0.04,
            "_default": 0.03,
        }
    )
    # Named scenario multipliers applied on top of the inflation-adjusted baseline.
    scenarios: dict[str, float] = field(
        default_factory=lambda: {
            "conservative": 1.10,
            "expected": 1.03,
            "lean": 0.97,
        }
    )
    # Manual overrides for specific categories. When a category has an override,
    # its projected annual amount is pinned to the override value instead of being
    # computed from historical data. Use for volatile categories (taxes, large
    # one-offs, cash) where the weighted average produces misleading results.
    # Format: {"category_name": {"annual": 19500, "note": "user expects lower"}}
    overrides: dict[str, dict] = field(default_factory=dict)
    # Threshold for flagging volatile categories. Categories with coefficient of
    # variation (CV) above this across years are flagged in the analysis output and
    # projected at the median instead of weighted average (unless overridden above).
    volatile_cv_threshold: float = 0.80


@dataclass
class MoneyMapConfig:
    """Top-level configuration for a MoneyMap analysis run."""
    household: str
    income: float
    transactions: list[AccountConfig]
    projection_year: int = field(
        default_factory=lambda: datetime.date.today().year + 1
    )
    bills: list[BillConfig] = field(default_factory=list)
    debts: list[DebtConfig] = field(default_factory=list)
    projection: ProjectionConfig = field(default_factory=ProjectionConfig)


# ---------------------------------------------------------------------------
# Path helpers
# ---------------------------------------------------------------------------

def defaults_path() -> Path:
    """Return the path to the package defaults directory."""
    return Path(__file__).parent / "defaults"


def resolve_file(name: str, working_dir: Path | str | None = None) -> Path:
    """Return the path to a named config file.

    Checks <working_dir>/<name> first; falls back to the package defaults.
    Raises FileNotFoundError if neither location has the file.
    """
    if working_dir is not None:
        candidate = Path(working_dir) / name
        if candidate.exists():
            return candidate
    pkg_default = defaults_path() / name
    if pkg_default.exists():
        return pkg_default
    raise FileNotFoundError(
        f"Config file '{name}' not found in working dir "
        f"({working_dir!r}) or package defaults ({defaults_path()})"
    )


# ---------------------------------------------------------------------------
# Default-file loaders
# ---------------------------------------------------------------------------

def load_taxonomy(working_dir: Path | str | None = None) -> dict[str, Any]:
    """Load the budget taxonomy YAML."""
    path = resolve_file("taxonomy.yaml", working_dir)
    with path.open() as fh:
        return yaml.safe_load(fh)


def load_category_rules(working_dir: Path | str | None = None) -> list[dict[str, str]]:
    """Load the merchant pattern rules YAML."""
    path = resolve_file("category_rules.yaml", working_dir)
    with path.open() as fh:
        data = yaml.safe_load(fh)
    return data.get("rules", [])


def load_category_mappings(working_dir: Path | str | None = None) -> dict[str, Any]:
    """Load the source-app category crosswalk YAML."""
    path = resolve_file("category_mappings.yaml", working_dir)
    with path.open() as fh:
        return yaml.safe_load(fh)


# ---------------------------------------------------------------------------
# Main config loader
# ---------------------------------------------------------------------------

def _parse_account(raw: dict[str, Any]) -> AccountConfig:
    return AccountConfig(
        file=str(raw["file"]),
        format=str(raw.get("format", "generic")),
        column_map=raw.get("column_map"),
        amount_sign=raw.get("amount_sign"),
    )


def _parse_bill(raw: dict[str, Any]) -> BillConfig:
    return BillConfig(
        name=str(raw["name"]),
        amount=float(raw["amount"]),
        category=str(raw.get("category", "Uncategorized")),
        frequency=str(raw.get("frequency", "monthly")),
    )


def _parse_debt(raw: dict[str, Any]) -> DebtConfig:
    return DebtConfig(
        name=str(raw["name"]),
        balance=float(raw["balance"]),
        apr=float(raw["apr"]),
        payment=float(raw["payment"]),
        min_payment=float(raw["min_payment"]) if "min_payment" in raw else None,
    )


def _parse_projection(raw: dict[str, Any] | None) -> ProjectionConfig:
    if raw is None:
        return ProjectionConfig()
    defaults = ProjectionConfig()
    year_weights_raw = raw.get("year_weights", defaults.year_weights)
    # YAML keys are strings when they come from a mapping; coerce to int.
    year_weights = {int(k): float(v) for k, v in year_weights_raw.items()}
    total = sum(year_weights.values())
    if abs(total - 1.0) > 1e-6:
        raise ValueError(
            f"projection.year_weights must sum to 1.0, got {total:.4f}"
        )
    # Parse overrides: {"Taxes": {"annual": 19500, "note": "..."}, ...}
    overrides_raw = raw.get("overrides", {})
    overrides = {}
    for cat_name, ov in overrides_raw.items():
        overrides[str(cat_name)] = {
            "annual": float(ov.get("annual", 0)),
            "note": str(ov.get("note", "")),
        }

    volatile_cv = float(raw.get("volatile_cv_threshold", defaults.volatile_cv_threshold))

    return ProjectionConfig(
        year_weights=year_weights,
        inflation={str(k): float(v) for k, v in raw.get("inflation", defaults.inflation).items()},
        scenarios={str(k): float(v) for k, v in raw.get("scenarios", defaults.scenarios).items()},
        overrides=overrides,
        volatile_cv_threshold=volatile_cv,
    )


def load_config(path: Path | str) -> MoneyMapConfig:
    """Read and validate a MoneyMap YAML config file.

    Required keys: household, income, transactions (list with at least one entry).
    All other keys are optional and fall back to documented defaults.

    Raises:
        FileNotFoundError: if path does not exist.
        KeyError: if a required field is missing.
        ValueError: if a field value is invalid (e.g. year_weights don't sum to 1).
    """
    config_path = Path(path)
    if not config_path.exists():
        raise FileNotFoundError(f"Config file not found: {config_path}")

    with config_path.open() as fh:
        raw: dict[str, Any] = yaml.safe_load(fh)

    if not raw:
        raise ValueError(f"Config file is empty: {config_path}")

    # Required fields
    if "household" not in raw:
        raise KeyError("Config missing required field: 'household'")
    if "income" not in raw:
        raise KeyError("Config missing required field: 'income'")
    if "transactions" not in raw or not raw["transactions"]:
        raise KeyError("Config missing required field: 'transactions' (must be a non-empty list)")

    transactions = [_parse_account(a) for a in raw["transactions"]]
    bills = [_parse_bill(b) for b in raw.get("bills", [])]
    debts = [_parse_debt(d) for d in raw.get("debts", [])]
    projection = _parse_projection(raw.get("projection"))

    default_year = datetime.date.today().year + 1
    projection_year = int(raw.get("projection_year", default_year))

    return MoneyMapConfig(
        household=str(raw["household"]),
        income=float(raw["income"]),
        transactions=transactions,
        projection_year=projection_year,
        bills=bills,
        debts=debts,
        projection=projection,
    )
