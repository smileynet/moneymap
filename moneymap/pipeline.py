"""pipeline.py — Core ETL orchestrator for MoneyMap transaction analysis.

Pipeline stages
---------------
load_transactions  Read all account CSVs into a single raw DataFrame.
categorize         Applied per source inside run_pipeline; adds budget_category,
                   is_transfer, is_income.
clean_transactions Drop pending rows, filter transfers and income, flag duplicates.
enrich_transactions Add derived columns (year, month, year_month, signed_amount,
                   is_recurring, amount_bucket).

run_pipeline       Convenience function that chains all stages.
"""
from __future__ import annotations

import re
from pathlib import Path

import pandas as pd

from .categorize import categorize_df, compile_rules
from .config import MoneyMapConfig, load_category_mappings, load_category_rules, resolve_file
from .importers import import_file

# ---------------------------------------------------------------------------
# Amount-bucket thresholds  (upper-exclusive bounds)
# ---------------------------------------------------------------------------

_AMOUNT_BUCKETS: list[tuple[float, str]] = [
    (25.0, "<$25"),
    (100.0, "$25-100"),
    (500.0, "$100-500"),
    (2000.0, "$500-2000"),
]
_AMOUNT_BUCKET_MAX = ">$2000"


# ---------------------------------------------------------------------------
# Stage 1: Load
# ---------------------------------------------------------------------------


def load_transactions(config: MoneyMapConfig) -> pd.DataFrame:
    """Load all account CSVs listed in *config* and concatenate into one DataFrame.

    Each AccountConfig entry is imported via the appropriate format handler.
    The returned DataFrame contains all raw rows; no cleaning or categorization
    is applied.

    Args:
        config: Loaded MoneyMapConfig (from ``config.load_config()``).

    Returns:
        Concatenated DataFrame in the standard import schema.

    Raises:
        FileNotFoundError: if any referenced CSV does not exist.
    """
    frames: list[pd.DataFrame] = []
    for account_cfg in config.transactions:
        path = Path(account_cfg.file)
        if not path.exists():
            raise FileNotFoundError(
                f"Transaction file not found: {path} "
                f"(referenced in config for format={account_cfg.format!r})"
            )
        df = import_file(path, account_cfg)
        frames.append(df)

    if not frames:
        raise ValueError("config.transactions is empty; nothing to load.")

    combined = pd.concat(frames, ignore_index=True)
    # Ensure date is typed correctly after concat.
    combined["date"] = pd.to_datetime(combined["date"])
    return combined


# ---------------------------------------------------------------------------
# Stage 2: Clean
# ---------------------------------------------------------------------------


def _first_word(text: str) -> str:
    """Return the first contiguous run of letters in *text*, uppercased."""
    m = re.search(r"[A-Za-z]+", text)
    return m.group(0).upper() if m else ""


def clean_transactions(df: pd.DataFrame) -> pd.DataFrame:
    """Filter and flag a categorized DataFrame.

    Steps (in order):

    1. **Drop pending rows**: rows where ``is_pending`` is True.
    2. **Drop transfers**: rows where ``is_transfer`` is True.
    3. **Drop income**: rows where ``is_income`` is True.
    4. **Flag cross-source duplicates**: for each row, check whether another
       row from a *different* source has a date within ±1 calendar day, an
       amount within ±$0.05, and the same first alphabetic word in the
       description.  Matching rows are flagged with ``is_duplicate_suspect=True``
       but are not dropped — the caller can inspect or remove them.

    Row counts before each step are stored in ``df.attrs`` for reporting:
      ``original_len``, ``pending_removed``, ``transfer_removed``,
      ``income_removed``.

    Args:
        df: Categorized DataFrame (must have is_pending, is_transfer, is_income
            columns; typically produced by categorize_df).

    Returns:
        Cleaned copy of the DataFrame with an added ``is_duplicate_suspect``
        column.
    """
    original_len = len(df)

    # 1. Pending
    pending_mask = df.get("is_pending", pd.Series(False, index=df.index)).astype(bool)
    df = df[~pending_mask].copy()
    pending_removed = int(pending_mask.sum())

    # 2. Transfers
    transfer_mask = df.get("is_transfer", pd.Series(False, index=df.index)).astype(bool)
    df = df[~transfer_mask].copy()
    transfer_removed = int(transfer_mask.sum())

    # 3. Income
    income_mask = df.get("is_income", pd.Series(False, index=df.index)).astype(bool)
    df = df[~income_mask].copy()
    income_removed = int(income_mask.sum())

    # Persist counts for summarize / reporting use.
    df.attrs["original_len"] = original_len
    df.attrs["pending_removed"] = pending_removed
    df.attrs["transfer_removed"] = transfer_removed
    df.attrs["income_removed"] = income_removed

    # 4. Cross-source duplicate detection.
    df = _flag_duplicates(df)

    return df


def _flag_duplicates(df: pd.DataFrame) -> pd.DataFrame:
    """Add ``is_duplicate_suspect`` column marking cross-source near-duplicates.

    A row is flagged when another row from a *different* source satisfies all
    three conditions:
      - Date within ±1 calendar day.
      - abs(amount) within $0.05.
      - First alphabetic word of description matches (case-insensitive).

    The check is O(n²) but household transaction volumes (hundreds to low
    thousands) make this acceptable.  Only cross-source pairs are considered
    because intra-source duplicates are typically benign split transactions.
    """
    df = df.copy()
    n = len(df)
    df["is_duplicate_suspect"] = False

    if n == 0 or df["source"].nunique() < 2:
        # Nothing to deduplicate if there is only one source.
        return df

    dates = df["date"].values
    amounts = df["amount"].values
    sources = df["source"].values
    descs = df["description"].fillna("").values
    first_words = [_first_word(str(d)) for d in descs]

    flagged = [False] * n

    for i in range(n):
        if flagged[i]:
            continue
        for j in range(i + 1, n):
            if sources[i] == sources[j]:
                continue
            # Date proximity: pandas Timedelta comparison via numpy int64 ns.
            date_diff = abs((dates[i] - dates[j]).astype("timedelta64[D]").astype(int))
            if date_diff > 1:
                continue
            # Amount proximity.
            if abs(float(amounts[i]) - float(amounts[j])) > 0.05:
                continue
            # First-word match (empty words are treated as non-matching).
            fw_i, fw_j = first_words[i], first_words[j]
            if not fw_i or not fw_j or fw_i != fw_j:
                continue
            flagged[i] = True
            flagged[j] = True

    df["is_duplicate_suspect"] = flagged
    return df


# ---------------------------------------------------------------------------
# Stage 3: Enrich
# ---------------------------------------------------------------------------


def enrich_transactions(df: pd.DataFrame) -> pd.DataFrame:
    """Add derived analytical columns to a cleaned DataFrame.

    Columns added:

    ``year``            int   Calendar year of the transaction date.
    ``month``           int   Calendar month (1–12).
    ``year_month``      str   'YYYY-MM' string for grouping.
    ``signed_amount``   float Negative for refund/credit rows (amount < 0),
                             positive for spending rows. Equivalent to ``amount``
                             after clean_transactions removes income/transfers.
    ``is_recurring``    bool  True when the description appears in ≥ 6 distinct
                             calendar months within at least one calendar year.
                             Placeholder: set to False until sufficient data
                             history is available.
    ``amount_bucket``   str   Size bracket: '<$25', '$25-100', '$100-500',
                             '$500-2000', '>$2000'.

    Args:
        df: Cleaned DataFrame from ``clean_transactions``.

    Returns:
        Enriched copy of the DataFrame.
    """
    df = df.copy()

    dates = pd.to_datetime(df["date"])
    df["year"] = dates.dt.year
    df["month"] = dates.dt.month
    df["year_month"] = dates.dt.strftime("%Y-%m")

    # signed_amount: positive = spending, negative = refund.
    # After clean_transactions removes income and transfers, amount's sign
    # already encodes this, but we make it explicit.
    df["signed_amount"] = df["amount"]

    # is_recurring: description in ≥ 6 distinct months within any single year.
    if "year" in df.columns and len(df) > 0:
        month_counts = (
            df.groupby(["description", "year"])["month"]
            .nunique()
            .rename("distinct_months")
            .reset_index()
        )
        recurring_descs = month_counts.loc[
            month_counts["distinct_months"] >= 6, "description"
        ].unique()
        df["is_recurring"] = df["description"].isin(recurring_descs)
    else:
        df["is_recurring"] = False

    # amount_bucket: based on absolute amount.
    def _bucket(amt: float) -> str:
        abs_amt = abs(amt)
        for threshold, label in _AMOUNT_BUCKETS:
            if abs_amt < threshold:
                return label
        return _AMOUNT_BUCKET_MAX

    df["amount_bucket"] = df["amount"].apply(_bucket)

    return df


# ---------------------------------------------------------------------------
# Full pipeline
# ---------------------------------------------------------------------------


def run_pipeline(
    config: MoneyMapConfig,
    working_dir: Path | str | None = None,
) -> pd.DataFrame:
    """Execute the full ETL pipeline: load → categorize → clean → enrich.

    Categorization is applied per source format before concatenation so each
    account's raw category labels are translated using the correct mapping
    section from category_mappings.yaml.

    Args:
        config:      Loaded MoneyMapConfig.
        working_dir: Optional directory searched for override YAML files
                     (category_rules.yaml, category_mappings.yaml).  Falls
                     back to package defaults when not provided.

    Returns:
        Fully processed expense DataFrame (transfers and income removed).
    """
    # Load auxiliary config files (user overrides take precedence).
    rules_data = load_category_rules(working_dir)
    rules = compile_rules(rules_data)
    mappings = load_category_mappings(working_dir)

    # Load and categorize each account separately (each may have a different
    # source format and thus a different mappings section).
    frames: list[pd.DataFrame] = []
    for account_cfg in config.transactions:
        path = Path(account_cfg.file)
        if not path.is_absolute() and working_dir:
            path = Path(working_dir) / path
        if not path.exists():
            raise FileNotFoundError(f"Transaction file not found: {path}")

        raw_df = import_file(path, account_cfg)
        cat_df = categorize_df(raw_df, rules, mappings, account_cfg.format)
        frames.append(cat_df)

    if not frames:
        raise ValueError("config.transactions is empty; nothing to process.")

    combined = pd.concat(frames, ignore_index=True)
    combined["date"] = pd.to_datetime(combined["date"])

    cleaned = clean_transactions(combined)
    enriched = enrich_transactions(cleaned)
    return enriched
