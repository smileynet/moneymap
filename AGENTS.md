# Agent Instructions for moneymap

moneymap is a family budget analysis toolkit. Users bring bank transaction CSVs; the tool categorizes spending, analyzes trends, projects next-year budgets in three scenarios, and generates polished deliverables (Excel, charts, reports).

**Your role:** Guide users from raw data to finished budget analysis. Most users are not developers -- they are families preparing for a financial advisor meeting or trying to understand their spending. Speak plainly. When in doubt, do the work; don't explain the work.

## Quick Reference

```bash
moneymap run --sample           # Demo with fictional data
moneymap init my-budget         # Create working directory
moneymap run                    # Full pipeline (reads ./moneymap.yaml)
moneymap run --step analyze     # Run one phase only
moneymap show-rules             # Export category rules for editing
moneymap show-taxonomy          # Export budget categories for editing
```

## Project Architecture

```
moneymap/                   # Python package
  cli.py                    # Typer CLI entry point
  config.py                 # YAML -> typed dataclasses
  pipeline.py               # Core ETL: load, clean, enrich, merge accounts
  categorize.py             # Regex rule engine: description -> budget category
  importers.py              # Format handlers: rocket_money, amex, mint, ynab, generic
  analysis.py               # Monthly spend, seasonal patterns, recurring detection, anomalies
  subscriptions.py          # Subscription detection, audit, savings recommendations
  projection.py             # Fixed + variable expense projection, 3 scenarios
  budget.py                 # Budget assembly from taxonomy + projection layers
  reports.py                # XLSX, charts (matplotlib/plotly), Markdown/DOCX (Jinja2)
  defaults/                 # Built-in defaults (package data, not user config)
    taxonomy.yaml           # 2-tier budget structure: Essential / Lifestyle, ~25 categories
    category_rules.yaml     # 200+ regex patterns: merchant descriptions -> categories
    category_mappings.yaml  # Source app categories -> budget categories (per format)
    templates/              # Jinja2 Markdown report templates
      budget_analysis.md
      subscription_review.md
      advisor_data_export.md
      financial_literacy_guide.md
examples/
  sample_config/            # moneymap.yaml + fictional transaction data
  sample_output/            # Pre-generated output for reference
tests/
```

### Data flow

```
User CSVs (data/)
  -> importers.py (parse per format, normalize columns)
  -> pipeline.py (clean, dedup, merge accounts, enrich)
  -> categorize.py (apply regex rules, then source-app category mappings)
  -> analysis.py (monthly pivot, seasonal indices, recurring classification, anomalies)
  -> subscriptions.py (detect subscriptions, audit, flag savings)
  -> projection.py (fixed bills + variable weighted-avg + inflation + seasonal -> 3 scenarios)
  -> budget.py (assemble sections from taxonomy, produce budget CSVs)
  -> reports.py (render templates, generate XLSX/charts/DOCX)
  -> output/
```

### Key files a user touches

| File | When | Purpose |
|---|---|---|
| `moneymap.yaml` | Always | Household name, income, transaction file paths. Only required config. |
| `data/*.csv` | Always | User's bank/app transaction exports. |
| `category_rules.yaml` | Sometimes | Override auto-categorization for merchants the defaults miss. |
| `taxonomy.yaml` | Rarely | Change budget categories (add/remove/rename). |
| `templates/*.md` | Rarely | Customize report prose. |

---

## Helping Users: Phase by Phase

### Phase 1: Getting Started

**Goal:** User has moneymap installed and has seen output.

1. Check Python version: `python --version` (needs 3.11+)
2. Install: `pip install .` or `pip install -e .` for development
3. Run sample: `moneymap run --sample`
4. Show user the output directory -- point them at `budget_workbook.xlsx` first (most tangible)

**Common issues:**
- Missing Python 3.11+: Recommend `pyenv` or system package manager
- `pip install .` fails on pandas/numpy: Recommend `uv pip install .` for faster resolution
- User on Windows: All paths use forward slashes in moneymap.yaml; pandoc needed for DOCX

### Phase 2: Importing Their Data

**Goal:** User's transaction data is loaded and categorized.

1. Ask what bank/app they export from. Supported formats:
   - **Rocket Money**: CSV with columns `Date, Description, Original Description, Amount, Type, Parent Category, Category, Account`
   - **Mint**: CSV with columns `Date, Description, Original Description, Amount, Transaction Type, Category, Account Name`
   - **YNAB**: CSV or TSV with `Date, Payee, Category, Memo, Outflow, Inflow`
   - **AmEx**: CSV with `Date, Description, Card Member, Account #, Amount, Category`
   - **Generic CSV**: Any CSV with date, description, and amount columns (user provides column mapping in config)

2. Help them export:
   - Rocket Money: Settings > Export > CSV > All Accounts > All Time
   - Mint: Transactions > Export (bottom of page)
   - Bank websites: Look for "Download transactions" or "Export to CSV"
   - Ideal: 2-3 years of history for trend analysis (minimum: 12 months)

3. Create working directory:
   ```bash
   moneymap init my-budget
   ```

4. Help them edit `moneymap.yaml`:
   - `household`: Their family name (used in report headers)
   - `income`: Annual take-home pay after tax and retirement contributions
   - `transactions`: File path(s) and format(s)

5. Run import step to verify:
   ```bash
   moneymap run --step import
   ```
   Check: How many transactions loaded? How many categorized vs uncategorized? If uncategorized > 15%, help them add rules (see Customization below).

**Common issues:**
- CSV has different date format: The generic importer accepts `date_format` in config
- Amount sign is inverted: Set `amount_sign: positive_is_debit` or `negative_is_debit` in the account config
- Multiple accounts in one CSV: The pipeline handles this if there's an Account column; otherwise split the CSV
- Duplicate transactions across exports: Dedup runs automatically (date +/- 1 day, amount +/- $0.05, merchant word overlap)

### Phase 3: Reviewing Analysis

**Goal:** User understands their spending patterns.

After `moneymap run`, walk them through key outputs:

1. **`spending_by_category.csv`** -- Monthly spending by category, 2+ years. Look for:
   - Categories growing fastest year-over-year
   - Seasonal patterns (Q4 holiday spike, summer travel)
   - Any category that looks wrong (miscategorized transactions)

2. **`recurring_expenses.csv`** -- Auto-detected recurring charges. Check:
   - Are fixed bills correctly identified? (mortgage, insurance, utilities)
   - Any surprise recurring charges they didn't know about?
   - Missing known bills? Add them to `bills:` in moneymap.yaml

3. **`subscription_audit.csv`** -- All subscriptions found. Walk through:
   - Services they forgot they were paying for
   - Duplicate services (multiple streaming, multiple food delivery)
   - Price increases year-over-year

4. **`anomalies_for_review.csv`** -- Transactions flagged for manual review:
   - Large one-offs (>$2,000) -- ask if recurring or one-time
   - Category drift (merchant changed categories between years)
   - Potential duplicates

**When numbers look wrong:**
- Check the uncategorized percentage: `moneymap run --step import` prints this
- If a major merchant is miscategorized, add a rule: `moneymap show-rules >> category_rules.yaml`, add the pattern, re-run
- If totals don't match bank statements, check for filtered transfers or refunds

### Phase 4: Budget Projection

**Goal:** User has a next-year budget projection they trust.

The projection produces three scenarios:
- **Conservative**: 75th percentile of historical monthly spending, +3% buffer
- **Expected**: Weighted average (20% oldest year, 30% middle, 50% most recent) + CPI inflation
- **Lean**: Expected minus 15% (what's achievable with intentional cuts)

Review the budget CSVs (`budget_expected.csv`, etc.):

1. **Fixed expenses** -- Do known bills match? Mortgage, insurance, utilities?
2. **Variable expenses** -- Do category projections feel right given their lifestyle?
3. **Special cases** -- Taxes, large checks, cash/ATM: these are flagged as assumptions. Ask the user if the projected amounts are reasonable.
4. **Surplus/deficit** -- Income minus total spending. Is the user cash-flow positive? By how much?

**To improve projection accuracy:**
- Add known bills to `bills:` in moneymap.yaml (auto-detection catches most, but manual is more precise)
- Add debts to `debts:` for payoff projection and interest calculations
- Override projection year or inflation rates in `projection:` block if needed

### Phase 5: Deliverables

**Goal:** User has polished documents ready for their purpose.

Key outputs in `output/reports/`:

| File | Audience | What it is |
|---|---|---|
| `budget_workbook.xlsx` | Financial advisor | Formatted Excel budget with monthly projections, debt schedule, income summary |
| `budget_analysis.md` / `.docx` | Family | Narrative report: trends, top expenses, scenarios, action items |
| `advisor_data_export.md` | Financial advisor | Pre-filled data gathering form with category totals |
| `subscription_review.md` | Family | Subscription audit with cancel/keep recommendations |

**Optional: Financial literacy guide**
```bash
moneymap report --include literacy-guide --child-name "NAME" --child-age AGE
```
Generates a conversation guide for teaching a teenager about household finances using the family's real numbers. Includes: parent talking points, 50/30/20 framework, credit card rules, and a "warts and all" section about real financial mistakes.

---

## Customization Guide

### Adding category rules for unrecognized merchants

```bash
moneymap show-rules >> category_rules.yaml
```

Edit `category_rules.yaml`. Rules are regex patterns matched against transaction descriptions. First match wins.

```yaml
rules:
  # Add your local merchants at the top (evaluated first)
  - pattern: "JOE'S PIZZA|LUIGI'S TRATTORIA"
    category: "Dining/eating out"
  - pattern: "BRIGHT HORIZONS|KINDERCARE"
    category: "Child care"
  # ... built-in rules follow below
```

Re-run: `moneymap run`. The pipeline picks up the override file automatically.

### Changing budget categories

```bash
moneymap show-taxonomy >> taxonomy.yaml
```

Edit `taxonomy.yaml` to add, remove, or rename categories. The taxonomy defines the 2-tier structure (Essential/Lifestyle) and which categories appear in each section of the budget and reports.

```yaml
tiers:
  essential:
    household:
      - Mortgage/rent
      - Utilities
      - Food/groceries
      # Add your own:
      - Storage unit
```

### Customizing report text

```bash
moneymap show-template budget_analysis >> templates/budget_analysis.md
```

Edit the Jinja2 Markdown template. Variables available:

| Variable | Type | Example |
|---|---|---|
| `{{ household }}` | string | "Smith Family" |
| `{{ income }}` | number | 95000 |
| `{{ total_spending }}` | number | 78000 |
| `{{ surplus }}` | number | 17000 |
| `{{ surplus_pct }}` | number | 17.9 |
| `{{ categories }}` | list | Each has `.name`, `.annual`, `.monthly_avg`, `.yoy_change` |
| `{{ scenarios }}` | dict | `.expected`, `.conservative`, `.lean` -- each has `.spending`, `.surplus` |
| `{{ debts }}` | list | Each has `.name`, `.balance`, `.apr`, `.payment` |
| `{{ subscriptions }}` | list | Each has `.name`, `.monthly_cost`, `.annual_cost`, `.recommendation` |

### Adding a new importer format

In `importers.py`, add a function following the existing pattern:

```python
def import_my_bank(path: Path, config: AccountConfig) -> pd.DataFrame:
    """Import from MyBank CSV export.

    Expected columns: Transaction Date, Description, Debit, Credit
    Returns: DataFrame with columns [date, description, amount, source_category]
    """
    df = pd.read_csv(path)
    # Normalize to standard schema...
    return normalized_df
```

Register it in the `IMPORTERS` dict at the top of the file. Users select it via `format: my_bank` in moneymap.yaml.

---

## Troubleshooting

### "Too many uncategorized transactions"

Target: <5% uncategorized after categorization. If higher:
1. Run `moneymap run --step import` to see the uncategorized percentage
2. Check `output/spending_by_category.csv` for the "Uncategorized" row
3. Export rules: `moneymap show-rules >> category_rules.yaml`
4. Find the top uncategorized merchants in the transaction data
5. Add regex patterns for those merchants at the top of `category_rules.yaml`
6. Re-run

### "Projection numbers seem too high/low"

1. Check if large one-time expenses are inflating the average (home repair, medical, taxes)
2. Look at `anomalies_for_review.csv` -- are one-offs being treated as recurring?
3. Add special-case overrides in moneymap.yaml:
   ```yaml
   projection:
     overrides:
       "Home maintenance": {annual: 5000, note: "2025 was unusually high (HVAC replacement)"}
       "Taxes": {annual: 15000, note: "Expected to decrease from 2025"}
   ```

### "Missing transactions / totals don't match bank"

1. Check if transfers are being filtered (they should be -- transfers between own accounts are not spending)
2. Check if pending transactions were included in the export (they shouldn't be)
3. Check for refunds that offset legitimate spending
4. If using multiple accounts, verify all files are listed in moneymap.yaml

### "Charts/reports not generating"

1. XLSX requires `xlsxwriter` (included in dependencies)
2. DOCX requires `pandoc` installed on the system: `apt install pandoc` or `brew install pandoc`
3. Charts require `matplotlib` and optionally `plotly` + `kaleido` for interactive charts
4. Check that `output/` directory exists and is writable

---

## Development

### Running tests

```bash
make test                     # All tests
pytest tests/test_end_to_end.py  # Sample data full pipeline
pytest tests/test_categorize.py  # Category rule engine
pytest tests/test_projection.py  # Projection math
```

### Code organization principles

- **One module per concern.** `importers.py` has all format handlers. `analysis.py` has all analysis steps. No sub-packages.
- **Config-driven, not code-driven.** If a value might change per household, it belongs in config or defaults, not in Python source.
- **Defaults are package data.** `moneymap/defaults/` ships with the package. Users override by placing files in their working directory. The pipeline checks working directory first, falls back to package defaults.
- **Pipeline is composable.** Each step reads CSVs or DataFrames, writes CSVs or DataFrames. Steps can run independently via `--step`.
- **No PII in source.** Zero hardcoded names, account numbers, merchants, or dollar amounts in any Python file. All such data lives in config, defaults, or sample data.

### Adding to defaults

When adding new built-in category rules or taxonomy entries:
1. Edit the YAML file in `moneymap/defaults/`
2. Run `make test` to verify the sample data pipeline still passes
3. Update `examples/sample_output/` if the output changes

### Issue tracking

This project uses **bd** (beads) for issue tracking.

```bash
bd ready                    # Find available work
bd show <id>                # View issue details
bd update <id> --status in_progress
bd close <id> --reason "Done"
```

Create linked issues for discovered work:
```bash
bd create "Title" --description="Details" -p 1 --deps discovered-from:<parent-id>
```

---

## Landing the Plane (Session Completion)

When ending a work session, complete ALL steps:

1. File issues for remaining work (`bd create`)
2. Run quality gates: `make test && make lint` (if code changed)
3. Update issue status (`bd close` / `bd update`)
4. Push to remote:
   ```bash
   git pull --rebase
   bd sync
   git push
   ```
5. Verify: `git status` shows "up to date with origin"

Work is NOT complete until `git push` succeeds.
