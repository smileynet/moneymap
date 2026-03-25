# moneymap

**Map where your money goes and where it's headed.**

moneymap turns your bank transaction history into a complete family budget analysis: categorized spending, trend analysis, subscription audit, next-year projections in three scenarios, and polished deliverables ready for a financial advisor meeting.

## Quick Start

```bash
pip install .
moneymap run --sample
```

This runs the full pipeline on included sample data. Output appears in `output/` -- open `output/reports/budget_workbook.xlsx` to see the result.

## Use Your Own Data

```bash
moneymap init my-budget
cd my-budget
```

Then use Claude Code / Oh My Pi instead of editing files manually. Give it a directive like:

```text
Open this moneymap working directory and set it up for my household.

Update moneymap.yaml with:
- household: "Your Family"
- income: 95000 annual take-home
- transactions: data/transactions.csv in rocket_money format

Then tell me which CSV exports to drop into data/ and run the pipeline.
```

Export transactions from your bank or budgeting app, drop the CSV in `data/`, then have Claude Code / OMP run:

```bash
moneymap run
```

Output includes:
- **Interactive dashboard** -- single HTML file with hover tooltips, visible-by-default trend lines, ranked YoY delta bars, and scenario headroom/overage cues
- **Excel budget** with monthly projections and debt schedule
- **Narrative report** with trends, top expenses, and action items
- **Charts** -- spending donut, monthly trends, seasonal radar, cash flow Sankey, debt payoff
- **Subscription audit** with cancel/keep recommendations

![Sample Spending Breakdown](examples/sample_output/spending_breakdown.png)

## What It Does

1. **Import** -- Reads CSV exports from Rocket Money, Mint, YNAB, AmEx, or any bank (via generic CSV importer)
2. **Categorize** -- 85+ built-in merchant patterns sort transactions into budget categories automatically
3. **Analyze** -- Monthly spending trends, seasonal patterns, recurring expense detection, anomaly flagging
4. **Project** -- Next-year budget using weighted historical averages + CPI inflation, in three scenarios:
   - **Conservative** -- 75th percentile of historical spending + 3% buffer
   - **Expected** -- Weighted average (recent years weighted higher) + inflation
   - **Lean** -- Expected minus 15% (achievable with intentional cuts)
5. **Report** -- Formatted Excel budget, Markdown/Word narrative report, charts, subscription review

## Configuration

moneymap uses progressive disclosure -- start simple, customize when you need to.

**Required** (3 fields in `moneymap.yaml`):
- `household` -- Your family name (used in report headers)
- `income` -- Annual take-home pay (needed for surplus calculation)
- `transactions` -- File path(s) and format(s) for your CSV exports

**Optional** (better accuracy):
- `bills` -- Known fixed monthly expenses (otherwise auto-detected)
- `debts` -- Credit cards / loans for payoff projection
- `projection.overrides` -- Pin volatile categories to specific amounts

```yaml
# Override volatile categories that the formula gets wrong
projection:
  overrides:
    Taxes:
      annual: 19500
      note: "User expects lower than last year"
    Cash/ATM:
      annual: 2000
      note: "Most ATM cash goes to bills already listed above"
```

**Power user** (override built-in defaults with Claude Code / OMP):

| Want to change | Ask Claude Code / OMP to do this |
|---|---|
| Category rules | `Run moneymap show-rules, save the output as category_rules.yaml, add patterns for these merchants, then rerun moneymap.` |
| Budget categories | `Run moneymap show-taxonomy, save it as taxonomy.yaml, and reshape the categories for this household.` |
| Source app mappings | `Run moneymap show-mappings, save it as category_mappings.yaml, and adjust the source-category mapping.` |
| Report templates | `Run moneymap show-template budget_analysis, save it under templates/, and customize the tone for this family.` |

moneymap auto-detects these override files in your working directory after the agent creates them.

## Supported Formats

| Source | Format name | Notes |
|---|---|---|
| Rocket Money | `rocket_money` | Primary supported format |
| Mint | `mint` | Intuit Mint CSV export |
| YNAB | `ynab` | You Need A Budget export |
| American Express | `amex` | AmEx activity download |
| Any bank CSV | `generic` | You provide column mapping in config |

## How Projections Work

moneymap uses a three-tier approach:

1. **Fixed expenses** (mortgage, insurance, subscriptions) -- projected at their known amount
2. **Variable expenses** (groceries, dining, fuel) -- projected from weighted historical average + CPI inflation, distributed by seasonal pattern, in three scenarios (conservative/expected/lean)
3. **Overrides** (taxes, cash, one-time items) -- user-pinned amounts that bypass the formula

Categories with high year-over-year volatility (CV > 0.80) are automatically projected at the median instead of the weighted average, preventing outlier years from distorting the budget.

## Privacy

moneymap is local-first by design:
- All processing happens on your machine -- no cloud services, no API calls
- No bank credentials stored or requested -- you export CSVs yourself
- No telemetry, no analytics, no tracking
- All data stays in your working directory
- If you add custom category rules, those stay local too

## Requirements

- Python 3.11+
- Optional: `pandoc` for Word document generation

## License

MIT