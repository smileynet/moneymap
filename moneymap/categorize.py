"""categorize.py — Regex rule engine that maps transaction descriptions to budget categories.

Design
------
Categorization happens in two passes:

1. **Source-app mapping**: The source application's raw category label (e.g.
   Rocket Money's "Groceries") is translated to a budget category using a YAML
   crosswalk (defaults/category_mappings.yaml).  This also sets the
   ``is_transfer`` and ``is_income`` flags from the source's exclude/income
   lists so that the pipeline can filter those rows before analysis.

2. **Regex rule refinement**: Rows whose budget_category is still 'Uncategorized'
   or 'Shopping' (generic) are re-evaluated against compiled regex patterns
   applied to the transaction description.  First match wins; falls back to
   'Uncategorized'.

Rules are evaluated in the order they appear in category_rules.yaml.  Put more
specific patterns before broader ones (e.g. "PAYPAL *ITCH IO" before "PAYPAL").
"""
from __future__ import annotations

import re
from typing import NamedTuple

import pandas as pd

# ---------------------------------------------------------------------------
# Rule types
# ---------------------------------------------------------------------------


class Rule(NamedTuple):
    """A compiled regex paired with its target budget category."""
    pattern: re.Pattern[str]
    category: str


# Categories that are too generic to trust from the source app; the regex
# engine will try to refine them.
_GENERIC_CATEGORIES: frozenset[str] = frozenset({"Uncategorized", "Shopping"})


# ---------------------------------------------------------------------------
# Public API — rule compilation
# ---------------------------------------------------------------------------


def compile_rules(rules_data: list[dict[str, str]]) -> list[Rule]:
    """Compile a list of YAML-loaded rule dicts into a list of Rule objects.

    Each item in *rules_data* must have keys ``pattern`` (a regex string) and
    ``category`` (the target budget category label).  Invalid patterns are
    skipped with a warning rather than crashing the entire rule set.

    Args:
        rules_data: List of dicts, typically from ``config.load_category_rules()``.

    Returns:
        Ordered list of compiled Rule objects; first match wins at runtime.
    """
    compiled: list[Rule] = []
    for i, item in enumerate(rules_data):
        raw_pattern = item.get("pattern", "")
        category = item.get("category", "Uncategorized")
        if not raw_pattern:
            continue
        try:
            compiled.append(Rule(re.compile(raw_pattern, re.IGNORECASE), category))
        except re.error as exc:
            # A bad pattern in the YAML should not silently discard all later rules.
            import warnings
            warnings.warn(
                f"Skipping rule #{i} ({raw_pattern!r}): invalid regex — {exc}",
                stacklevel=2,
            )
    return compiled


# ---------------------------------------------------------------------------
# Public API — single-transaction categorization
# ---------------------------------------------------------------------------


def normalize_description(raw: str) -> str:
    """Strip transaction-system boilerplate from a description.

    Removes:
    - Optional "PENDING - " prefix
    - "POS WITHDRAWAL - ", "EXTERNAL WITHDRAWAL - ", "IAT WITHDRAWAL - " prefixes
    - "Frgn Fee Incl <amount>" infix (international transaction noise)

    Collapses any resulting runs of whitespace and strips the result.
    """
    # Remove POS/External/IAT withdrawal boilerplate and optional PENDING prefix.
    desc = re.sub(
        r"^(?:PENDING\s*-\s*)?"
        r"(?:(?:POS|EXTERNAL|IAT)\s+(?:WITHDRAWAL|DEPOSIT)\s*-\s*)?",
        "",
        raw,
        flags=re.IGNORECASE,
    )
    # Remove foreign-fee infix: "Frgn Fee Incl 1.23"
    desc = re.sub(r"Frgn\s+Fee\s+Incl\s+[\d.]+\s*", "", desc, flags=re.IGNORECASE)
    # Collapse repeated whitespace.
    return re.sub(r"\s{2,}", " ", desc).strip()


def categorize_transaction(
    description: str,
    existing_category: str,
    rules: list[Rule],
) -> str:
    """Return the best budget category for a single transaction.

    If *existing_category* is not generic (not 'Uncategorized' or 'Shopping'),
    it is returned unchanged — the source app already gave a useful label.

    For generic categories the compiled *rules* are scanned in order against
    the normalised description.  The first matching rule's category is returned.
    Falls back to 'Uncategorized' when no rule fires.

    Args:
        description:       Transaction description (raw or already normalised).
        existing_category: Category label already assigned by the source app
                           (or from a prior mapping pass).
        rules:             Compiled rule list from :func:`compile_rules`.

    Returns:
        Budget category string.
    """
    if existing_category not in _GENERIC_CATEGORIES:
        return existing_category

    desc = normalize_description(description)
    for rule in rules:
        if rule.pattern.search(desc):
            return rule.category

    return "Uncategorized"


# ---------------------------------------------------------------------------
# Public API — DataFrame-level categorization
# ---------------------------------------------------------------------------


def categorize_df(
    df: pd.DataFrame,
    rules: list[Rule],
    mappings: dict,
    source_format: str,
) -> pd.DataFrame:
    """Apply full categorization to a single-source DataFrame.

    Two-pass process:

    1. **Source mapping**: Uses ``mappings[source_format]`` (loaded from
       category_mappings.yaml) to translate the raw ``category`` column to a
       ``budget_category`` column.  Also sets ``is_transfer`` (category in the
       source's exclude list) and ``is_income`` (category in the source's
       income list).

    2. **Regex refinement**: Rows where ``budget_category`` is 'Uncategorized'
       or 'Shopping' are re-evaluated with the compiled regex *rules* applied
       to the transaction description (``original_description`` preferred,
       falls back to ``description``).

    The input DataFrame is not mutated; a copy is returned.

    Args:
        df:            DataFrame in the standard import schema.
        rules:         Compiled rules from :func:`compile_rules`.
        mappings:      Full mappings dict from ``config.load_category_mappings()``.
        source_format: Key into *mappings* (e.g. ``'rocket_money'``).

    Returns:
        DataFrame with added columns: ``budget_category``, ``is_transfer``,
        ``is_income``.
    """
    df = df.copy()
    source_cfg: dict = mappings.get(source_format, {})
    cat_map: dict[str, str] = source_cfg.get("mappings", {})
    exclude_set: frozenset[str] = frozenset(source_cfg.get("exclude", []))
    income_set: frozenset[str] = frozenset(source_cfg.get("income", []))

    # ----------------------------------------------------------------
    # Pass 1: source-app category → budget_category
    # ----------------------------------------------------------------
    raw_cat = df["category"].fillna("Uncategorized")

    # For Rocket Money (and Mint) the parent_category column is the reliable
    # signal for transfer rows; check it first when present.
    parent_cat: pd.Series | None = None
    if "parent_category" in df.columns:
        parent_cat = df["parent_category"].fillna("")

    # Transfer flag: category (or parent_category when available) is in exclude list.
    if parent_cat is not None:
        df["is_transfer"] = (
            raw_cat.isin(exclude_set) | parent_cat.isin(exclude_set)
        )
    else:
        df["is_transfer"] = raw_cat.isin(exclude_set)

    # Income flag: category in income list.
    df["is_income"] = raw_cat.isin(income_set)

    # Map category → budget_category; unmapped values stay as-is.
    df["budget_category"] = raw_cat.map(cat_map).fillna(raw_cat)

    # Transfers and income get explicit labels so downstream analysis is clear.
    df.loc[df["is_transfer"], "budget_category"] = "Transfer"
    df.loc[df["is_income"], "budget_category"] = "Income"

    # ----------------------------------------------------------------
    # Pass 2: regex refinement for still-generic rows
    # ----------------------------------------------------------------
    needs_refinement = df["budget_category"].isin(_GENERIC_CATEGORIES)
    if needs_refinement.any():
        # Prefer original_description when available; fall back to description.
        desc_col = (
            df["original_description"].where(
                df.get("original_description", pd.Series(dtype=str)) != "",
                df["description"],
            )
            if "original_description" in df.columns
            else df["description"]
        )
        df.loc[needs_refinement, "budget_category"] = (
            desc_col[needs_refinement]
            .apply(lambda d: categorize_transaction(d, "Uncategorized", rules))
        )

    return df
