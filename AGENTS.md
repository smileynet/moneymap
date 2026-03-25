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
    category_rules.yaml     # 85+ regex patterns: merchant descriptions -> categories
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
4. Show user the output directory -- point them at `budget_dashboard.html` first (interactive, most tangible), then `reports/budget_workbook.xlsx`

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

4. Have Claude Code / OMP update `moneymap.yaml` instead of asking the user to edit it manually:
   - set `household` to their family name (used in report headers)
   - set `income` to annual take-home pay after tax and retirement contributions
   - set `transactions` to the file path(s) and format(s) for the CSV exports they will place in `data/`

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
- If a major merchant is miscategorized, have Claude Code / OMP run `moneymap show-rules`, save `category_rules.yaml`, add the pattern, and re-run
- If totals don't match bank statements, check for filtered transfers or refunds

### Phase 4: Budget Projection

**Goal:** User has a next-year budget projection they trust.

The projection uses a three-tier approach:
- **Fixed**: Known bills from config + auto-detected recurring expenses. Same across all scenarios.
- **Variable**: Weighted historical average + CPI inflation + seasonal distribution. Three scenarios apply multipliers (conservative 1.10, expected 1.03, lean 0.97).
- **Overrides**: User-pinned amounts that bypass the formula entirely. Critical for volatile categories.

**Volatile category auto-detection**: Categories with coefficient of variation > 0.80 across years are automatically projected at the median instead of the weighted average. This prevents outlier years (e.g., a $28K tax year after two $8K years) from distorting the projection.

Review the budget CSVs (`budget_expected.csv`, etc.):

1. **Fixed expenses** -- Do known bills match? Mortgage, insurance, utilities?
2. **Variable expenses** -- Do category projections feel right given their lifestyle?
3. **Volatile categories** -- Taxes, large checks, cash/ATM: these often need overrides. The formula doesn't handle categories that swing 50%+ year-over-year.
4. **Surplus/deficit** -- Income minus total spending. Is the user cash-flow positive?

**To improve projection accuracy:**
- Add known bills to `bills:` in moneymap.yaml (prevents double-counting with auto-detection)
- Add debts to `debts:` for payoff projection and interest calculations
- Add `projection.overrides` for volatile categories:
  ```yaml
  projection:
    overrides:
      Taxes:
        annual: 19500
        note: "User expects lower than last year"
      Cash/ATM:
        annual: 2000
        note: "Most cash spending is already in bills above"
  ```
- Have Claude Code / OMP export `category_rules.yaml` from `moneymap show-rules` and add custom rules to reduce the Uncategorized bucket -- every dollar moved out of Uncategorized improves projection accuracy

**Common projection issues (from real-world testing):**
- Projection seems too high: Check for categories being double-counted (both in config bills AND auto-detected). Adding a bill to config automatically excludes that category from auto-detection.
- Taxes projected unreasonably high: Add an override. Tax payments are too volatile for weighted-average projection.
- Uncategorized is 20%+ of spending: Add merchant rules. The built-in 85 rules cover major national chains but miss local merchants.

### Phase 5: Deliverables

**Goal:** User has polished documents ready for their purpose.

Key outputs in `output/`:

| File | Audience | What it is |
|---|---|---|
| `budget_dashboard.html` | Everyone | Interactive HTML dashboard with KPI cards and 9 Plotly charts -- open in any browser, hover for details |
| `reports/budget_workbook.xlsx` | Financial advisor | Formatted Excel budget with monthly projections, debt schedule, income summary |
| `reports/budget_analysis.md` / `.docx` | Family | Narrative report: trends, top expenses, scenarios, action items |
| `reports/advisor_data_export.md` | Financial advisor | Pre-filled data gathering form with category totals |
| `reports/subscription_review.md` | Family | Subscription audit with cancel/keep recommendations |
| `charts/*.png` | Print / embed | Static chart images (spending donut, trends, seasonal, debt payoff) |

**Optional: Financial literacy guide**
```bash
moneymap report --include literacy-guide --child-name "NAME" --child-age AGE
```
Generates a conversation guide for teaching a teenager about household finances using the family's real numbers. Includes: parent talking points, 50/30/20 framework, credit card rules, and a "warts and all" section about real financial mistakes.

---

## Customization Guide

### Overriding volatile category projections

Some categories are too volatile for the weighted-average formula (taxes, large one-time purchases, cash). Ask Claude Code / OMP to pin these with overrides in `moneymap.yaml`:

```yaml
projection:
  overrides:
    Taxes:
      annual: 19500
      note: "User expects lower than 2025"
    Cash/ATM:
      annual: 2000
      note: "Most cash is cleaning/landscaping already in bills"
    Home maintenance/repairs:
      annual: 5000
      note: "2025 was one-time HVAC replacement"
```

Overrides bypass both the weighted-average formula AND scenario multipliers. The user said exactly this amount -- don't second-guess it.

**When to suggest overrides to the user:**
- Any category where spending varies 50%+ year-over-year
- Tax payments (always volatile unless estimated quarterly amounts are known)
- Cash/ATM withdrawals (when the user confirms what cash goes to)
- Home maintenance in years with major one-time repairs
- Any category where the user says "that number is wrong" about the projection

### Adding category rules for unrecognized merchants

Use Claude Code / OMP to export and update the rules file:

```bash
moneymap show-rules >> category_rules.yaml
```

Then direct the agent to add regex patterns for the missing merchants at the top of the file and rerun `moneymap run`.

### Changing budget categories

Use Claude Code / OMP to export and adjust the taxonomy file:

```bash
moneymap show-taxonomy >> taxonomy.yaml
```

Then tell the agent which categories to add, remove, or rename. The taxonomy defines the 2-tier structure (Essential/Lifestyle) and which categories appear in each section of the budget and reports.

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
Use Claude Code / OMP to export and customize the template file:

```bash
moneymap show-template budget_analysis >> templates/budget_analysis.md
```

Then tell the agent how to rewrite the Jinja2 Markdown template for the audience and tone you want. Variables available:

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
3. Have Claude Code / OMP export rules: `moneymap show-rules >> category_rules.yaml`
4. Find the top uncategorized merchants in the transaction data
5. Have the agent add regex patterns for those merchants at the top of `category_rules.yaml`
6. Re-run

### "Projection numbers seem too high/low"

1. **Check for double-counting**: If a bill is both in `bills:` config AND auto-detected from transactions, it's counted twice. Adding a bill to config automatically prevents auto-detection for that category.
2. **Check volatile categories**: Taxes, home maintenance, cash/ATM are the usual suspects. Look at their year-over-year history -- if it swings 50%+, the weighted average will over-project. Add an override.
3. **Check uncategorized size**: A large Uncategorized bucket means the tool couldn't categorize those transactions, so they inflate the projection. Add merchant rules to shrink it.
4. Add overrides for categories the user knows better:
   ```yaml
   projection:
     overrides:
       Taxes: {annual: 19500, note: "User expects lower than 2025"}
       Cash/ATM: {annual: 2000, note: "Most cash is bills already"}
       Home maintenance/repairs: {annual: 5000, note: "2025 was one-time HVAC"}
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
