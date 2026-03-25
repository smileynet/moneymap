import re
from pathlib import Path

import pandas as pd
import pytest

from moneymap.analysis import detect_recurring, monthly_spend, seasonal_patterns
from moneymap.budget import build_all_scenarios, write_budget_csvs
from moneymap.config import load_taxonomy
from moneymap.pipeline import run_pipeline
from moneymap.projection import project_all


def test_full_pipeline(sample_config, sample_config_dir, tmp_path, monkeypatch):
    # ── 1. Run pipeline ──────────────────────────────────────────────────────
    # pipeline resolves transaction paths relative to cwd
    monkeypatch.chdir(sample_config_dir)
    df = run_pipeline(sample_config, working_dir=sample_config_dir)

    # ── 2. Shape assertions ──────────────────────────────────────────────────
    for col in ("date", "description", "amount", "budget_category", "year_month"):
        assert col in df.columns, f"missing column: {col}"

    assert len(df) > 100, f"expected >100 rows, got {len(df)}"
    assert "budget_category" in df.columns

    uncategorized_fraction = (df["budget_category"] == "Uncategorized").mean()
    assert uncategorized_fraction < 0.20, (
        f"too many Uncategorized rows: {uncategorized_fraction:.1%}"
    )

    # ── 3. monthly_spend ─────────────────────────────────────────────────────
    monthly_df = monthly_spend(df)
    assert not monthly_df.empty
    assert monthly_df.index.name == "category"
    # At least one column should look like YYYY-MM
    yyyy_mm_pattern = re.compile(r"^\d{4}-\d{2}$")
    assert any(
        yyyy_mm_pattern.match(str(col)) for col in monthly_df.columns
    ), "monthly_df has no YYYY-MM column"

    # ── 4. seasonal_patterns ─────────────────────────────────────────────────
    seasonal_df = seasonal_patterns(monthly_df)
    assert isinstance(seasonal_df, pd.DataFrame)

    # ── 5. detect_recurring ──────────────────────────────────────────────────
    recurring_df = detect_recurring(df)
    assert isinstance(recurring_df, pd.DataFrame)

    # ── 6. project_all ───────────────────────────────────────────────────────
    projections = project_all(sample_config, monthly_df, seasonal_df, recurring_df)
    assert isinstance(projections, dict)
    assert set(projections.keys()) == {"fixed", "variable"}
    assert isinstance(projections["fixed"], pd.DataFrame)
    assert isinstance(projections["variable"], pd.DataFrame)

    # ── 7. build_all_scenarios ───────────────────────────────────────────────
    taxonomy = load_taxonomy(working_dir=sample_config_dir)
    budgets = build_all_scenarios(
        projections["fixed"], projections["variable"], taxonomy, sample_config
    )
    assert set(budgets.keys()) == {"conservative", "expected", "lean"}
    for scenario, budget_df in budgets.items():
        assert "grand_total" in budget_df["row_type"].values, (
            f"budget '{scenario}' missing grand_total row"
        )

    # ── 8. write_budget_csvs ─────────────────────────────────────────────────
    write_budget_csvs(budgets, tmp_path)
    assert (tmp_path / "budget_expected.csv").exists()
