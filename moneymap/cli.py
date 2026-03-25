"""cli.py — Typer command-line interface for MoneyMap.

Entry point registered in pyproject.toml as ``moneymap = "moneymap.cli:app"``.

Commands:
  run           Full pipeline or individual steps.
  init          Create a working directory with a starter config.
  show-rules    Print built-in category_rules.yaml.
  show-taxonomy Print built-in taxonomy.yaml.
  show-mappings Print built-in category_mappings.yaml.
  show-template Print a named Markdown template.
"""

from __future__ import annotations

from pathlib import Path

import typer

from moneymap import reports  # reports.py is built alongside this module
from moneymap.config import defaults_path, load_config, load_taxonomy

app = typer.Typer(help="moneymap -- Map where your money goes")


# ---------------------------------------------------------------------------
# run
# ---------------------------------------------------------------------------

@app.command()
def run(
    sample: bool = typer.Option(
        False, "--sample", help="Use built-in sample data"
    ),
    config: Path = typer.Option(
        Path("moneymap.yaml"), "--config", "-c", help="Path to config YAML"
    ),
    step: str = typer.Option(
        "all", "--step", "-s",
        help="Pipeline step: import|analyze|project|report|all",
    ),
    output_dir: Path = typer.Option(
        Path("output"), "--output", "-o", help="Output directory"
    ),
) -> None:
    """Run the MoneyMap pipeline (all steps or a single named step)."""
    # ---- Lazy imports of pipeline modules ---------------------------------
    # These modules do not yet exist; importing them here (not at module level)
    # means `moneymap --help` works even when they are absent.
    try:
        from moneymap import pipeline
    except ImportError:
        typer.echo("Error: moneymap.pipeline is not yet available.", err=True)
        raise typer.Exit(code=1)

    try:
        from moneymap import analysis
    except ImportError:
        typer.echo("Error: moneymap.analysis is not yet available.", err=True)
        raise typer.Exit(code=1)

    try:
        from moneymap import subscriptions
    except ImportError:
        typer.echo("Error: moneymap.subscriptions is not yet available.", err=True)
        raise typer.Exit(code=1)

    try:
        from moneymap import projection
    except ImportError:
        typer.echo("Error: moneymap.projection is not yet available.", err=True)
        raise typer.Exit(code=1)

    try:
        from moneymap import budget
    except ImportError:
        typer.echo("Error: moneymap.budget is not yet available.", err=True)
        raise typer.Exit(code=1)

    # ---- Resolve config path ----------------------------------------------
    if sample:
        config = (
            Path(__file__).parent.parent / "examples" / "sample_config" / "moneymap.yaml"
        )
        typer.echo("Using sample config")

    config_path = config.resolve()
    working_dir = config_path.parent

    # ---- Load config -------------------------------------------------------
    try:
        cfg = load_config(config_path)
    except (FileNotFoundError, KeyError, ValueError) as exc:
        typer.echo(f"Error loading config: {exc}", err=True)
        raise typer.Exit(code=1)

    # ---- Pipeline execution -----------------------------------------------
    try:
        transactions_df = None
        monthly_df = None
        seasonal_df = None
        recurring_df = None
        subs_df = None
        budgets: dict = {}
        analysis_data: dict = {}

        if step in ("all", "import"):
            typer.echo("Step: import")
            transactions_df = pipeline.run_pipeline(cfg, working_dir)
            typer.echo(f"  Loaded {len(transactions_df)} transactions")

        if step in ("all", "analyze"):
            if transactions_df is None:
                typer.echo("Error: --step analyze requires import first.", err=True)
                raise typer.Exit(code=1)
            typer.echo("Step: analyze")
            monthly_df = analysis.monthly_spend(transactions_df)
            seasonal_df = analysis.seasonal_patterns(monthly_df)
            recurring_df = analysis.detect_recurring(transactions_df)
            subs_df = subscriptions.detect_subscriptions(recurring_df, transactions_df)
            subs_df = subscriptions.audit_subscriptions(subs_df, transactions_df)
            yoy_df = analysis.year_over_year(monthly_df)
            analysis_data = {
                "monthly": monthly_df,
                "seasonal": seasonal_df,
                "recurring": recurring_df,
                "subscriptions": subs_df,
                "categories": yoy_df,
            }

        if step in ("all", "project"):
            if transactions_df is None:
                typer.echo("Error: --step project requires import first.", err=True)
                raise typer.Exit(code=1)
            typer.echo("Step: project")
            if monthly_df is None:
                monthly_df = analysis.monthly_spend(transactions_df)
            if seasonal_df is None:
                seasonal_df = analysis.seasonal_patterns(monthly_df)
            if recurring_df is None:
                recurring_df = analysis.detect_recurring(transactions_df)
            proj = projection.project_all(cfg, monthly_df, seasonal_df, recurring_df)
            taxonomy = load_taxonomy(working_dir)
            budgets = budget.build_all_scenarios(
                proj["fixed"], proj["variable"], taxonomy, cfg
            )
            budget.write_budget_csvs(budgets, output_dir)
            typer.echo(f"  Wrote {len(budgets)} scenario CSVs to {output_dir}/")

        if step in ("all", "report"):
            if not budgets:
                typer.echo("Error: --step report requires project first.", err=True)
                raise typer.Exit(code=1)
            typer.echo("Step: report")
            reports.generate_all(
                budgets, monthly_df, recurring_df, subs_df,
                cfg, output_dir, working_dir,
                analysis_data=analysis_data,
            )
            # Interactive HTML dashboard
            from moneymap.dashboard import generate_dashboard
            dash_path = generate_dashboard(
                budgets, monthly_df, seasonal_df, subs_df, cfg, output_dir,
            )
            typer.echo(f"  Reports written to {output_dir}/reports/")
            typer.echo(f"  Dashboard: {dash_path}")

    except typer.Exit:
        raise
    except Exception as exc:  # noqa: BLE001
        typer.echo(f"Pipeline error: {exc}", err=True)
        import traceback; traceback.print_exc()
        raise typer.Exit(code=1)

    _print_summary(cfg, budgets, analysis_data)

def _print_summary(cfg, budgets: dict, analysis_data: dict) -> None:
    """Print a Rich console summary table after a successful run."""
    try:
        from rich.console import Console
        from rich.table import Table
        import pandas as pd

        console = Console()

        # Household / income
        table = Table(title=f"MoneyMap — {cfg.household}", show_header=True)
        table.add_column("Metric", style="bold")
        table.add_column("Value", justify="right")
        table.add_row("Household", cfg.household)
        table.add_row("Income", f"${cfg.income:,.0f}")
        table.add_row("Projection Year", str(cfg.projection_year))

        # Top spending categories
        cats_df = analysis_data.get("categories", pd.DataFrame())
        if not cats_df.empty and "annual" in cats_df.columns:
            top = cats_df.nlargest(5, "annual")
            table.add_section()
            table.add_row("[bold]Top Categories[/bold]", "")
            for _, row in top.iterrows():
                table.add_row(f"  {row['name']}", f"${row['annual']:,.0f}")

        # Surplus by scenario
        if budgets:
            table.add_section()
            table.add_row("[bold]Surplus by Scenario[/bold]", "")
            for scenario, bdf in budgets.items():
                import pandas as pd
                spending = (
                    bdf.loc[bdf["row_type"] == "total", "annual"].sum()
                    if not bdf.empty else 0.0
                )
                surplus = cfg.income - spending
                table.add_row(f"  {scenario.title()}", f"${surplus:,.0f}")

        console.print(table)

    except ImportError:
        # Rich not available — plain text fallback
        typer.echo(f"\n=== {cfg.household} ===")
        typer.echo(f"Income: ${cfg.income:,.0f}")
        typer.echo(f"Projection year: {cfg.projection_year}")


# ---------------------------------------------------------------------------
# init
# ---------------------------------------------------------------------------

def _starter_config() -> str:
    import datetime
    year = datetime.date.today().year + 1
    return f"""# moneymap configuration
# Docs: https://github.com/sambiggins/moneymap#configuration

# -- Required: your household --
household: "My Household"
income: 100000              # Annual take-home pay (after tax, 401k)

# -- Required: your transaction data --
# Export from your bank or budgeting app, drop CSVs in data/.
# Supported formats: rocket_money, mint, ynab, amex, generic
transactions:
  - file: data/transactions.csv
    format: generic

# -- Optional: known fixed bills (improves projection accuracy) --
# bills:
#   - name: \"Mortgage\"
#     amount: 2500
#     category: \"Mortgage/rent\"

# -- Optional: debts for payoff projection --
# debts:
#   - name: \"Credit Card\"
#     balance: 5000
#     apr: 22.99
#     payment: 500

# -- Optional: override projection year (default: next calendar year) --
# projection_year: {year}
"""


@app.command()
def init(
    directory: Path = typer.Argument(Path("."), help="Working directory to initialize"),
) -> None:
    """Create a working directory with a starter moneymap.yaml and data/ folder."""
    directory = directory.resolve()
    config_path = directory / "moneymap.yaml"

    if config_path.exists():
        typer.echo(
            f"Warning: {config_path} already exists. "
            "Remove it first if you want to reinitialize.",
            err=True,
        )
        raise typer.Exit(code=1)

    directory.mkdir(parents=True, exist_ok=True)
    (directory / "data").mkdir(exist_ok=True)
    config_path.write_text(_starter_config(), encoding="utf-8")

    typer.echo(f"Initialized MoneyMap workspace at {directory}")
    typer.echo("")
    typer.echo("Next steps:")
    typer.echo(f"  1. Edit {config_path} with your household name, income, and paths.")
    typer.echo(f"  2. Place transaction CSV files under {directory / 'data'}/")
    typer.echo("  3. Run: moneymap run")
    typer.echo("")
    typer.echo("To preview built-in category rules:")
    typer.echo("  moneymap show-rules")


# ---------------------------------------------------------------------------
# show-rules
# ---------------------------------------------------------------------------

@app.command(name="show-rules")
def show_rules() -> None:
    """Print the built-in category_rules.yaml to stdout."""
    path = defaults_path() / "category_rules.yaml"
    if not path.exists():
        typer.echo(f"Error: {path} not found.", err=True)
        raise typer.Exit(code=1)
    typer.echo(path.read_text(encoding="utf-8"))


# ---------------------------------------------------------------------------
# show-taxonomy
# ---------------------------------------------------------------------------

@app.command(name="show-taxonomy")
def show_taxonomy() -> None:
    """Print the built-in taxonomy.yaml to stdout."""
    path = defaults_path() / "taxonomy.yaml"
    if not path.exists():
        typer.echo(f"Error: {path} not found.", err=True)
        raise typer.Exit(code=1)
    typer.echo(path.read_text(encoding="utf-8"))


# ---------------------------------------------------------------------------
# show-mappings
# ---------------------------------------------------------------------------

@app.command(name="show-mappings")
def show_mappings() -> None:
    """Print the built-in category_mappings.yaml to stdout."""
    path = defaults_path() / "category_mappings.yaml"
    if not path.exists():
        typer.echo(f"Error: {path} not found.", err=True)
        raise typer.Exit(code=1)
    typer.echo(path.read_text(encoding="utf-8"))


# ---------------------------------------------------------------------------
# show-template
# ---------------------------------------------------------------------------

_KNOWN_TEMPLATES = [
    "budget_analysis",
    "subscription_review",
    "advisor_data_export",
    "financial_literacy_guide",
]


@app.command(name="show-template")
def show_template(
    name: str = typer.Argument(
        ...,
        help=(
            "Template name: "
            "budget_analysis|subscription_review|"
            "advisor_data_export|financial_literacy_guide"
        ),
    ),
) -> None:
    """Print a named Markdown template to stdout."""
    # Normalise: add .md extension if absent
    stem = name if not name.endswith(".md") else name[:-3]
    template_path = defaults_path() / "templates" / f"{stem}.md"

    if not template_path.exists():
        typer.echo(f"Template '{stem}' not found at {template_path}", err=True)
        available = [
            str(p.stem)
            for p in (defaults_path() / "templates").glob("*.md")
        ]
        if available:
            typer.echo(f"Available templates: {', '.join(sorted(available))}", err=True)
        else:
            typer.echo("No templates found in package defaults.", err=True)
        raise typer.Exit(code=1)

    typer.echo(template_path.read_text(encoding="utf-8"))


# ---------------------------------------------------------------------------
# Entry point
# ---------------------------------------------------------------------------

if __name__ == "__main__":
    app()
