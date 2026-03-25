# Proposal: moneymap -- Family Budget Analysis Toolkit

## What It Does

moneymap turns your bank transaction history into a complete family budget analysis:

1. **Import** -- Drop in CSV exports from your bank or budgeting app
2. **Categorize** -- Automatically sorts transactions into budget categories
3. **Analyze** -- Monthly trends, seasonal patterns, recurring expenses, subscription audit
4. **Project** -- Next-year budget in three scenarios (conservative / expected / lean)
5. **Report** -- Polished deliverables: Excel budget, charts, Markdown/Word reports

One command runs the full pipeline. Sample data included so you can try it in under 5 minutes.

---

## User Experience: What You See, Learn, and Do

### First 5 minutes (sample data)

```bash
git clone https://github.com/you/moneymap && cd moneymap
pip install .
moneymap run --sample
```

This runs the full pipeline on the included sample data (the fictional Armisen-Brownstein household from Portland). Output appears in `output/`:

```
output/
  budget_expected.csv         <-- Full budget projection
  budget_conservative.csv
  budget_lean.csv
  spending_by_category.csv    <-- Monthly spending pivot
  recurring_expenses.csv      <-- Detected recurring charges
  subscription_audit.csv      <-- All subscriptions found
  charts/
    spending_breakdown.png
    income_flow.png
    debt_payoff.png
    year_over_year.png
  reports/
    budget_analysis.md        <-- Full narrative report
    budget_analysis.docx
    budget_workbook.xlsx      <-- Formatted Excel budget
    subscription_review.md
```

The user sees real output immediately -- formatted reports, charts, a budget spreadsheet -- without configuring anything.

### Next 30 minutes (your own data)

```bash
moneymap init my-budget
cd my-budget
```

This creates a clean working directory:

```
my-budget/
  moneymap.yaml          <-- starter config for your agent to update
  data/                  <-- Drop your CSVs here
  output/                <-- Generated (gitignored)
```

Use Claude Code / Oh My Pi to configure the project instead of editing files by hand. Example prompt:

```text
Open this moneymap working directory and configure it for my household.

Set household to "Smith Family", income to 95000, and point transactions to
data/checking_2023_2025.csv in rocket_money format. Then tell me what files
you expect in data/ and run moneymap once everything is wired up.
```

That's it. Run:

```bash
moneymap run
```

Output appears in `output/`. Open `output/reports/budget_workbook.xlsx` in Excel.


### Customization (when you want it)

Power users can still override defaults, but the intended workflow is to have
Claude Code / OMP export and modify those files for you:

| Want to... | Ask the agent to... |
|---|---|
| Add merchants the auto-categorizer missed | `Run moneymap show-rules, save the output as category_rules.yaml, add patterns for these merchants, and rerun.` |
| Change budget categories | `Run moneymap show-taxonomy, save it as taxonomy.yaml, and reshape the budget categories.` |
| Map source app categories to budget categories | `Run moneymap show-mappings, save it as category_mappings.yaml, and adjust the mapping.` |
| Customize the report text | `Run moneymap show-template budget_analysis, save it under templates/, and rewrite it for this audience.` |
| Set inflation rates or projection weights | `Update the projection block in moneymap.yaml for this household and explain the tradeoffs.` |

The pattern: defaults are built into the package. Let the agent export any
override file it needs into the working directory, then rerun the pipeline.

### For a financial advisor meeting

```bash
moneymap run
# Hand your advisor:
#   output/reports/budget_workbook.xlsx     <-- Budget spreadsheet
#   output/reports/budget_analysis.docx     <-- Narrative report
#   output/reports/advisor_data_export.md   <-- Pre-filled data gathering form
```

### Teaching your kids about money

```bash
moneymap report --include literacy-guide --child-name "Sofia" --child-age 16
# Generates: output/reports/financial_literacy_guide.md
# A conversation guide using YOUR real budget numbers
```

---

## Project Structure

```
moneymap/
  README.md
  LICENSE                    <-- MIT
  pyproject.toml             <-- Python >=3.11, deps: pandas, typer, jinja2, etc.
  Makefile                   <-- make run, make test, make sample

  moneymap/                  <-- Python package
    __init__.py
    cli.py                   <-- Typer CLI (moneymap run, init, show-*)
    config.py                <-- YAML loader -> typed dataclasses
    pipeline.py              <-- Core ETL: load, clean, enrich, merge
    categorize.py            <-- Rule engine: regex patterns -> categories
    importers.py             <-- Format handlers: rocket_money, amex, mint, generic
    analysis.py              <-- Monthly spend, seasonal, recurring, anomalies
    subscriptions.py         <-- Subscription detection + audit
    projection.py            <-- Fixed + variable projection, 3 scenarios
    budget.py                <-- Budget assembly from projection layers
    reports.py               <-- XLSX, charts, Markdown/DOCX via Jinja2
    defaults/                <-- Built-in defaults (shipped as package data)
      taxonomy.yaml          <-- Budget category structure
      category_rules.yaml    <-- 85+ merchant -> category regex rules
      category_mappings.yaml <-- Rocket Money / Mint / YNAB -> budget categories
      templates/
        budget_analysis.md
        subscription_review.md
        advisor_data_export.md
        financial_literacy_guide.md

  examples/
    sample_config/           <-- Sample moneymap.yaml + sample data
      moneymap.yaml
      data/
        transactions.csv     <-- ~200 fictional transactions
        amex_activity.csv    <-- ~30 fictional AmEx rows
    sample_output/           <-- Pre-generated output for README screenshots
      budget_workbook.xlsx
      spending_breakdown.png

  tests/
    test_pipeline.py
    test_categorize.py
    test_projection.py
    test_end_to_end.py       <-- Full pipeline on sample data
```

### Why this structure (not deeper)

The original proposal had `src/importers/`, `src/analysis/`, `src/projection/`, `src/output/` -- four sub-packages with `__init__.py` files. That's overengineered for a tool this size. Each "package" had 2-3 modules.

Flat is better. One module per concern: `importers.py` (all format handlers in one file), `analysis.py` (monthly + seasonal + recurring + anomalies), `projection.py` (fixed + variable + scenarios). A reader opens the package and sees 11 files, each with a clear name. No hunting through nested directories.

---

## Config Philosophy: Progressive Disclosure

The #1 UX mistake in developer tools is front-loading configuration. moneymap uses progressive disclosure:

**Level 0: Zero config.** `moneymap run --sample` works out of the box.

**Level 1: Minimal config (90% of users).** One file, `moneymap.yaml`, with 3 required fields: household name, income, transaction file path. Everything else has defaults.

**Level 2: Customization (power users).** Override any default by exporting it to your working directory and editing. Category rules, taxonomy, templates, projection parameters -- all overridable, none required.

**Level 3: Extension (contributors).** Add a new importer format, contribute a taxonomy preset, write a custom template.

### What's NOT in the user-facing config

These are internal defaults with sensible values. Users never see them unless they ask:

| Setting | Default | Override method |
|---|---|---|
| Budget taxonomy (Essential/Lifestyle, ~25 categories) | Generic 2-tier household budget | Ask Claude Code / OMP to run `moneymap show-taxonomy`, save `taxonomy.yaml`, and update it |
| Category rules (85+ merchant patterns) | Common US merchants | Ask Claude Code / OMP to run `moneymap show-rules`, save `category_rules.yaml`, and add patterns |
| Source app category mappings | Rocket Money, Mint, YNAB presets | Ask Claude Code / OMP to run `moneymap show-mappings`, save `category_mappings.yaml`, and adjust mappings |
| Projection year weights | 20% / 30% / 50% (3yr recency) | Ask Claude Code / OMP to update the `projection:` block in `moneymap.yaml` |
| Inflation rates | BLS CPI-U 2024 rates by category | Ask Claude Code / OMP to update the `projection:` block in `moneymap.yaml` |
| Scenario definitions | Conservative=P75, Expected=weighted avg, Lean=85% | Ask Claude Code / OMP to update the `projection:` block in `moneymap.yaml` |
| Report templates | Built-in Jinja2 Markdown templates | Ask Claude Code / OMP to run `moneymap show-template <name>`, save it under `templates/`, and rewrite it |
| Recurring expense thresholds | 6+ months/year, CV < 0.40 | Ask Claude Code / OMP to update the `analysis:` block in `moneymap.yaml` |

### What IS in the user-facing config

Only things the tool genuinely cannot guess:

```yaml
household: "Your Family"        # Used in report headers
income: 95000                    # Annual take-home -- needed for surplus calc
transactions:                    # Where your data lives
  - file: data/transactions.csv
    format: rocket_money
```

Optional but high-value (the tool auto-detects these from transactions, but manual entry is more accurate):

```yaml
bills:                           # Known fixed monthly expenses
  - name: "Mortgage"
    amount: 2500
debts:                           # For payoff projection
  - name: "Visa"
    balance: 5000
    apr: 22.99
    payment: 500
```

---

## Sample Data: The Armisen-Brownstein Household

All sample data uses completely fictional people, merchants, and amounts.

**Fred & Carrie Armisen-Brownstein, Portland OR** (inspired by *Portlandia*)
- Combined take-home: $120,000/yr
- Cat named Chairman Meow, one rescued chicken
- Mortgage on a craftsman bungalow, one car loan, student loans
- Merchants: New Seasons Market, Powell's Books, Stumptown Coffee, Fred Meyer, Costco, Amazon, Netflix

**Sample transactions:** ~200 rows, 2023-01 to 2026-03
- Realistic patterns: seasonal grocery peaks, recurring subscriptions, a few anomalies
- Some uncategorized merchants to exercise the rule engine
- Duplicate-looking charges to exercise dedup

**Sample Excel workbook:** Monthly Bills (10 payees), Subscriptions (8 services), Debts (3 accounts)

**Sample AmEx CSV:** ~30 rows in standard AmEx format with fictional card member

**Pre-generated sample output:** Included in `examples/sample_output/` so the README can show screenshots without requiring the user to run anything first.

---

## CLI Design

Two commands cover 95% of usage. The rest are escape hatches for power users.

### Primary commands

| Command | What it does |
|---|---|
| `moneymap run` | Full pipeline: import, categorize, analyze, project, report |
| `moneymap init <dir>` | Create a working directory with starter moneymap.yaml |

### Options on `run`

| Flag | Effect |
|---|---|
| `--sample` | Run on built-in sample data (no config needed) |
| `--config PATH` | Use a specific config file (default: `./moneymap.yaml`) |
| `--step STEP` | Run only one phase: `import`, `analyze`, `project`, `report` |
| `--output PATH` / `-o` | Output directory (default: `./output`) |

### Inspection commands (export defaults for override)

| Command | What it does |
|---|---|
| `moneymap show-rules` | Print built-in category rules to stdout |
| `moneymap show-taxonomy` | Print built-in taxonomy to stdout |
| `moneymap show-mappings` | Print built-in source app category mappings to stdout |
| `moneymap show-template NAME` | Print a report template to stdout |

Pattern: ask Claude Code / OMP to run `moneymap show-X`, save the output as an override file, and edit it in the working directory. The pipeline auto-detects override files once the agent creates them.

---

## What Gets Preserved vs. Rewritten

### Preserved (methodology is the value)
- Weighted-average projection formula (20/30/50 year weights)
- CPI inflation adjustment by category
- Seasonal index computation and capping
- Three-scenario framework (Conservative / Expected / Lean)
- Recurring expense classification (Fixed/Regular/Occasional by frequency + CV)
- Subscription audit multi-source merge
- Anomaly detection (large transactions, category drift, duplicate suspects)
- Deduplication heuristics (date +/- 1 day, amount +/- $0.05, merchant overlap)
- Generic 2-tier budget taxonomy (Essential / Lifestyle, ~25 categories)
- Budget sheet section structure

### Rewritten (family-specific -> config-driven)
- Account mapping, file paths, household name -> moneymap.yaml
- Category rules -> built-in defaults, overridable
- Source app category mappings -> built-in defaults per format
- Fixed expenses -> optional moneymap.yaml section + auto-detection
- Chart data -> reads from generated CSVs
- Report text -> Jinja2 templates
- XLSX generation -> reads from budget CSVs

### Dropped
- chase_import.py (hardcoded transactions from PDF -> replaced by generic CSV importer)
- Filled advisor expense sheet PDF (filled form -> generate-your-own from data)
- Hardcoded expense reduction recommendations (replaced by data-driven framework)

---

## Deliverable Templates

Templates are Jinja2 Markdown files shipped as package defaults. Users can override by exporting and editing.

### 1. Budget Analysis Report
Sections: Summary, Year-over-Year Trends, Top 15 Line Items, Category-by-Category Analysis, Data Gaps, Action Items, Three Scenarios, Expense Reduction Opportunities, Methodology Appendix. The methodology appendix (projection formula, inflation sources, scenario definitions) is the intellectual core.

### 2. Advisor Data Export
Generic form for financial advisor meetings. 6 tables: Personal/Family Expenses, Income, Insurance, Taxes, Home, Vehicle. Maps to whatever taxonomy is active. Not branded to any specific advisor firm.

### 3. Subscription Review
Framework: Cancel, Evaluate, Keep, Investigate. Individual entries generated from subscription detection. Includes savings summary.

### 4. Financial Literacy Guide
For parents teaching kids about household finances using real budget data. 4 sections: Parent Guidelines, Conversation Agenda, Household Reality Sheet (your actual numbers), Personal Budget Guide (50/30/20, credit card rules). Generated via `moneymap report --include literacy-guide --child-name NAME`.

---

## Scope and Effort

### Phase 1: Scaffolding + sample data (S)
- Repo structure, pyproject.toml, Makefile
- Sample Armisen-Brownstein data (transactions, Excel, AmEx CSV)
- README with quick start

### Phase 2: Config + defaults (M)
- config.py: YAML loader with typed dataclasses, validation
- Ship built-in defaults: taxonomy.yaml, category_rules.yaml, category_mappings.yaml
- `moneymap show-*` commands to export defaults

### Phase 3: Pipeline + importers (L)
- pipeline.py: ETL (load, clean, enrich, merge) driven by config
- importers.py: rocket_money, amex, mint, ynab, generic_csv handlers
- categorize.py: rule engine reading from defaults or override file

### Phase 4: Analysis + subscriptions (M)
- analysis.py: monthly spend, seasonal, recurring, anomalies
- subscriptions.py: detection + audit + savings recommendations
- All reading from config, no hardcoded merchants or thresholds

### Phase 5: Projection + budget (M)
- projection.py: fixed (from config bills/debts + auto-detected recurring) + variable (weighted avg + inflation + seasonal)
- budget.py: assemble sections from taxonomy, 3 scenario CSVs

### Phase 6: Reports + charts (M)
- reports.py: Jinja2 template renderer -> Markdown -> DOCX, XLSX from budget CSVs
- Charts from CSVs (matplotlib: donut, ranked YoY delta bars, debt payoff; plotly: sankey)
- All 4 templates created with sample content

### Phase 7: Testing + docs (M)
- End-to-end test on sample data
- Unit tests for categorize, dedup, projection math
- README: quick start, config guide, methodology, screenshots
- Pre-generated sample output for README

**Estimated effort: ~20-30 hours.**

---

## Resolved Decisions

| Decision | Answer | Rationale |
|---|---|---|
| License | MIT | Local tool, max adoption, same as comparable tools |
| CLI framework | Typer | Type-hint CLI, Rich help output, negligible dep cost |
| Template engine | Jinja2 | Reports need conditionals + loops; already a pandas transitive dep |
| Taxonomy | Generic 2-tier (Essential/Lifestyle), extensible via YAML | No advisor-firm branding; users customize by exporting + editing |
| Literacy guide | Included as template | Differentiator; pedagogical framework fills a real gap |
| MVP scope | Ship complete (v1.0) | Polished output is the value proposition |
| Project name | **moneymap** | "Map where your money goes and where it's headed." 8 chars, PyPI available |

---

All decisions resolved. Ready for implementation at `~/code/moneymap`.
