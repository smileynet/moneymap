"""importers.py — CSV format handlers that normalize transaction exports to the standard schema.

Standard output columns
-----------------------
date                 datetime64[ns]  Transaction date.
description          str             Display description (cleaned when needed).
original_description str             Raw description from source, when available.
amount               float           Positive = debit/spending; negative = refund/credit.
category             str             Source application's own category label.
source               str             Format identifier ('rocket_money', 'amex', …).
account              str             Account/card identifier from source.
is_pending           bool            True when the transaction has not settled.

Additional column preserved when available:
parent_category      str             Parent/top-level category from source (Rocket Money,
                                     Mint).  Used by categorize.py for transfer detection.
"""
from __future__ import annotations

import re
from pathlib import Path
from typing import Any

import pandas as pd

from .config import AccountConfig

# ---------------------------------------------------------------------------
# Internal helpers
# ---------------------------------------------------------------------------

_MULTI_SPACE = re.compile(r" {2,}")

# Columns every importer must emit (in this order).
_BASE_COLS = [
    "date",
    "description",
    "original_description",
    "amount",
    "category",
    "source",
    "account",
    "is_pending",
]


def _col(df: pd.DataFrame, name: str, default: Any = "") -> pd.Series:
    """Return column *name* if it exists in *df*, else a Series of *default* values.

    *default* may be a scalar or a same-length Series (for chained fallbacks).
    """
    if name in df.columns:
        return df[name]
    if isinstance(default, pd.Series):
        return default
    dtype = bool if isinstance(default, bool) else type(default)
    return pd.Series([default] * len(df), index=df.index, dtype=dtype)


def _strip_strings(df: pd.DataFrame) -> pd.DataFrame:
    """Strip leading/trailing whitespace from all object-typed columns, in place."""
    for col in df.select_dtypes(include="object").columns:
        df[col] = df[col].str.strip()
    return df


def _parse_amount(series: pd.Series) -> pd.Series:
    """Strip currency symbols/commas and coerce to float."""
    return (
        series.astype(str)
        .str.replace(r"[$,]", "", regex=True)
        .pipe(pd.to_numeric, errors="coerce")
        .fillna(0.0)
    )


def _first_alphabetic_segment(raw: str) -> str:
    """Return everything before the first run of 2+ spaces (AmEx address stripping)."""
    return _MULTI_SPACE.split(str(raw).strip(), maxsplit=1)[0].strip()


def _ensure_base_cols(df: pd.DataFrame) -> pd.DataFrame:
    """Guarantee all base columns are present; return a copy with _BASE_COLS first."""
    df = df.copy()
    for col in _BASE_COLS:
        if col not in df.columns:
            df[col] = False if col == "is_pending" else ""
    # Preserve extra columns (e.g. parent_category) after the base ones.
    extra = [c for c in df.columns if c not in _BASE_COLS]
    return df[_BASE_COLS + extra]


# ---------------------------------------------------------------------------
# 1. Rocket Money
# ---------------------------------------------------------------------------


def import_rocket_money(path: str | Path, config: AccountConfig) -> pd.DataFrame:
    """Import a Rocket Money transaction CSV.

    Expected columns: Date, Description, Original Description, Amount,
    Type (Debit/Credit), Parent Category, Category, Account Name, Pending.

    Amount in the export is always non-negative; sign is derived from Type:
      Debit  → positive (spending / money out)
      Credit → negative (refund, income, or transfer — classified downstream)

    The ``parent_category`` column is preserved because transfer detection in
    categorize.py relies on it (Rocket Money sets Category to fine-grained
    sub-types while Parent Category reliably marks "Transfer" rows).
    """
    raw = pd.read_csv(path, dtype=str, keep_default_na=False)
    _strip_strings(raw)

    out = pd.DataFrame(index=raw.index)
    out["date"] = pd.to_datetime(_col(raw, "Date"), format="%m/%d/%y")
    out["description"] = _col(raw, "Description")
    out["original_description"] = _col(raw, "Original Description", "").where(
        _col(raw, "Original Description", "") != "", out["description"]
    )

    amounts = _parse_amount(_col(raw, "Amount"))
    type_col = _col(raw, "Type", "Debit").str.lower()
    # Credits become negative so callers can sum amounts directly.
    out["amount"] = amounts.where(type_col == "debit", -amounts)

    out["category"] = _col(raw, "Category", "Uncategorized")
    out["parent_category"] = _col(raw, "Parent Category", "")
    out["source"] = "rocket_money"
    out["account"] = _col(raw, "Account Name", _col(raw, "Account", ""))

    pending_raw = _col(raw, "Pending", "false").str.lower()
    out["is_pending"] = pending_raw == "true"

    return _ensure_base_cols(out)


# ---------------------------------------------------------------------------
# 2. American Express
# ---------------------------------------------------------------------------


def import_amex(path: str | Path, config: AccountConfig) -> pd.DataFrame:
    """Import an American Express activity CSV.

    Expected columns: Date (MM/DD/YYYY), Description, Card Member, Account #,
    Amount, Extended Details, Category.

    AmEx convention: positive Amount = charge (spending), negative = payment.
    This importer filters out payments (amount < 0) and rows whose description
    contains payment keywords, so the returned DataFrame contains only charges.

    AmEx descriptions embed location/address info after two or more spaces;
    only the first segment is kept as ``description``.
    """
    _PAYMENT_RE = re.compile(r"\bPAYMENT\b|\bTHANK\s+YOU\b", re.IGNORECASE)

    raw = pd.read_csv(path, dtype=str, keep_default_na=False)
    _strip_strings(raw)

    amounts = _parse_amount(_col(raw, "Amount"))
    descs = _col(raw, "Description").apply(_first_alphabetic_segment)

    # Identify payments: negative amount or payment keyword in description.
    is_payment = (amounts < 0) | descs.apply(lambda d: bool(_PAYMENT_RE.search(d)))

    raw = raw[~is_payment].copy()
    amounts = amounts[~is_payment]
    descs = descs[~is_payment]

    out = pd.DataFrame(index=raw.index)
    out["date"] = pd.to_datetime(_col(raw, "Date"), format="%m/%d/%Y")
    out["description"] = descs
    out["original_description"] = _col(raw, "Description")
    out["amount"] = amounts  # always positive after payment filter
    out["category"] = _col(raw, "Category", "Uncategorized")
    out["source"] = "amex"
    out["account"] = _col(raw, "Account #", _col(raw, "Card Member", ""))
    out["is_pending"] = False

    return _ensure_base_cols(out)


# ---------------------------------------------------------------------------
# 3. Mint
# ---------------------------------------------------------------------------


def import_mint(path: str | Path, config: AccountConfig) -> pd.DataFrame:
    """Import a Mint transaction CSV.

    Expected columns: Date, Description, Original Description, Amount,
    Transaction Type (debit/credit), Category, Account Name.

    Convention mirrors Rocket Money: Amount is non-negative; Transaction Type
    determines sign (debit = positive spending, credit = negative).
    """
    raw = pd.read_csv(path, dtype=str, keep_default_na=False)
    _strip_strings(raw)

    out = pd.DataFrame(index=raw.index)
    out["date"] = pd.to_datetime(_col(raw, "Date"))
    out["description"] = _col(raw, "Description")
    out["original_description"] = _col(raw, "Original Description", "").where(
        _col(raw, "Original Description", "") != "", out["description"]
    )

    amounts = _parse_amount(_col(raw, "Amount"))
    type_col = _col(raw, "Transaction Type", "debit").str.lower()
    out["amount"] = amounts.where(type_col == "debit", -amounts)

    out["category"] = _col(raw, "Category", "Uncategorized")
    out["parent_category"] = _col(raw, "Category Group", "")  # Mint uses Category Group
    out["source"] = "mint"
    out["account"] = _col(raw, "Account Name", "")
    out["is_pending"] = False

    return _ensure_base_cols(out)


# ---------------------------------------------------------------------------
# 4. YNAB
# ---------------------------------------------------------------------------


def import_ynab(path: str | Path, config: AccountConfig) -> pd.DataFrame:
    """Import a YNAB (You Need A Budget) transaction CSV.

    Expected columns: Date, Payee, Category, Memo, Outflow, Inflow.

    Amount = Outflow - Inflow.  Rows where Amount < 0 are inflows (income or
    transfers); Amount > 0 are outflows (spending).  No additional filtering is
    applied here — transfer detection is handled by categorize_df.

    YNAB transfer rows typically have a Category like 'Transfer : [Account]'.
    """
    raw = pd.read_csv(path, dtype=str, keep_default_na=False)
    _strip_strings(raw)

    outflow = _parse_amount(_col(raw, "Outflow"))
    inflow = _parse_amount(_col(raw, "Inflow"))

    out = pd.DataFrame(index=raw.index)
    out["date"] = pd.to_datetime(_col(raw, "Date"))
    out["description"] = _col(raw, "Payee", _col(raw, "Memo", ""))
    out["original_description"] = out["description"]
    out["amount"] = outflow - inflow
    out["category"] = _col(raw, "Category", "Uncategorized")
    out["source"] = "ynab"
    # YNAB exports do not include an account column; fill from config if possible.
    out["account"] = config.file  # best proxy available without additional YNAB export
    out["is_pending"] = _col(raw, "Cleared", "").str.lower().isin(["u", "uncleared"])

    return _ensure_base_cols(out)


# ---------------------------------------------------------------------------
# 5. Generic (column-mapped)
# ---------------------------------------------------------------------------


def import_generic(path: str | Path, config: AccountConfig) -> pd.DataFrame:
    """Import a CSV using an explicit column mapping from AccountConfig.

    ``config.column_map`` maps standard schema names to CSV column names, e.g.::

        column_map:
          date: "Transaction Date"
          description: "Merchant"
          amount: "Charge Amount"
          category: "Type"
          account: "Card"

    ``config.amount_sign`` controls the sign convention:
      - ``"positive_is_debit"`` (default): positive Amount = spending.
      - ``"positive_is_credit"``: positive Amount = credit/income; negated on import.

    Columns not supplied in column_map fall back to empty strings / False.
    """
    raw = pd.read_csv(path, dtype=str, keep_default_na=False)
    _strip_strings(raw)

    cmap: dict[str, str] = config.column_map or {}

    def _get(std_name: str, default: Any = "") -> pd.Series:
        csv_col = cmap.get(std_name)
        if csv_col and csv_col in raw.columns:
            return raw[csv_col]
        return pd.Series([default] * len(raw), index=raw.index)

    amounts = _parse_amount(_get("amount"))
    if config.amount_sign == "positive_is_credit":
        amounts = -amounts  # flip so positive = spending

    out = pd.DataFrame(index=raw.index)
    out["date"] = pd.to_datetime(_get("date"))
    out["description"] = _get("description")
    out["original_description"] = _get("original_description", "").where(
        _get("original_description", "") != "", out["description"]
    )
    out["amount"] = amounts
    out["category"] = _get("category", "Uncategorized")
    out["source"] = "generic"
    out["account"] = _get("account")
    out["is_pending"] = _get("is_pending", "false").str.lower() == "true"

    return _ensure_base_cols(out)


# ---------------------------------------------------------------------------
# 6. Dispatcher
# ---------------------------------------------------------------------------

_HANDLERS = {
    "rocket_money": import_rocket_money,
    "amex": import_amex,
    "mint": import_mint,
    "ynab": import_ynab,
    "generic": import_generic,
}


def import_file(path: str | Path, config: AccountConfig) -> pd.DataFrame:
    """Dispatch to the correct format handler based on ``config.format``.

    Args:
        path:   Path to the CSV file.
        config: AccountConfig instance describing the file format.

    Returns:
        DataFrame conforming to the standard schema.

    Raises:
        ValueError: if ``config.format`` is not a recognised handler name.
    """
    fmt = (config.format or "generic").lower()
    handler = _HANDLERS.get(fmt)
    if handler is None:
        raise ValueError(
            f"Unknown format {fmt!r}. Known formats: {sorted(_HANDLERS)}"
        )
    return handler(path, config)
