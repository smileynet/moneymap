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

Use Claude Code / Oh My Pi as an agent, not as a text editor. The most reliable workflow is: explore first, make a plan, then implement and verify. Start with a prompt like this:

```text
You are configuring a local-only moneymap workspace that contains sensitive household financial data.

INSTRUCTIONS
1. Explore the repository and working directory before making changes.
2. Update moneymap.yaml for this household.
3. Tell me which CSV exports belong in data/ and which format each one should use.
4. Once the files are present, run moneymap and verify the outputs.
5. If anything is ambiguous, propose the safest default and explain it.

CONTEXT
- household: "Your Family"
- annual take-home income: 95000
- primary transactions file: data/transactions.csv
- transaction format: rocket_money
- this repo is local-only and contains sensitive financial data

SECURITY CONSTRAINTS
- Do not create or configure any git remote.
- Do not upload files, paste raw transaction data into web tools, or use cloud services.
- Do not move data outside this working directory.
- Prefer local file reads and local commands only.
- Ask before any networked action that is not strictly required.

TASK
- Update moneymap.yaml with the household, income, and transaction settings above.
- Check whether any optional sections should be added (`bills`, `debts`, `projection.overrides`).
- Explain what additional CSVs would improve accuracy.
- Run the pipeline once the required files exist.

VERIFICATION
- Confirm which files were changed.
- Confirm which command was run.
- Summarize the key outputs generated in output/.
```

Export transactions from your bank or budgeting app, drop the CSVs in `data/`, then have Claude Code / OMP run `moneymap run` locally.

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

## Privacy and Security

moneymap is local-first by design:
- All processing happens on your machine -- no cloud services or hosted APIs are required
- No bank credentials are stored or requested -- you export CSVs yourself
- No telemetry, analytics, or background data sharing
- All generated outputs stay in your working directory unless you explicitly move them
- Custom category rules and templates stay local to your working directory

When using Claude Code / OMP with real financial data:
- Prefer a local session over cloud or browser-based workflows for sensitive households
- Keep the repo local-only unless you have scrubbed or replaced all real data with samples
- Review permissions carefully before approving network access or shell commands with side effects
- Do not paste raw CSV contents, account numbers, or transaction exports into public chats, issues, or screenshots
- Do not let the agent create a remote, push to GitHub, or fetch unrelated web content from a sensitive working directory
- Use the repo instructions (`AGENTS.md`, `CLAUDE.md` if present) to keep the workflow constrained and repeatable

Anti-patterns to avoid:
- Vague prompts like "set this up" with no verification criteria
- Letting the agent edit files before it has explored the repo and formed a plan
- Using sample-data repos and sensitive-data repos interchangeably
- Treating recurring merchant spend as a fixed subscription without checking cadence and amount stability
- Committing or screenshotting household-specific outputs before redacting them

## Requirements

- Python 3.11+
- Optional: `pandoc` for Word document generation

## License

MIT