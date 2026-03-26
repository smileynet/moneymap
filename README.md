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

Use Claude Code / Oh My Pi as an agent, not as a text editor. The best results come from a staged workflow: decide what data to capture, fetch the exports, analyze the first pass, resolve gaps, then review findings. Start with a prompt like this:

```text
You are helping me run moneymap in a local-only workspace that contains sensitive household financial data.

INSTRUCTIONS
1. Start by discussing what data we should capture before editing any files.
2. Tell me which accounts and exports we need, how much history is useful, and what questions this analysis can answer.
3. Give me source-specific instructions for how to export the data and what files should go in data/.
4. Once the files are present, update moneymap.yaml, run moneymap, and walk me through the first-pass analysis.
5. Identify data gaps or suspicious results, help me resolve them, and only then summarize the findings and next actions.

CONTEXT
- household: "Your Family"
- annual take-home income: 95000
- likely primary export: Rocket Money CSV
- this repo is local-only and contains sensitive financial data

SECURITY CONSTRAINTS
- Do not create or configure any git remote.
- Do not upload files, paste raw transaction data into web tools, or use cloud services.
- Do not move data outside this working directory.
- Prefer local file reads and local commands only.
- Ask before any networked action that is not strictly required.

TASK
- First, help me decide what data to capture.
- Then tell me exactly how to export it and what files should be placed in data/.
- After the files exist, update moneymap.yaml and run the pipeline.
- Review the outputs with me, resolve gaps, and then summarize findings.

VERIFICATION
- Confirm which files were changed.
- Confirm which command(s) were run.
- Summarize the outputs generated in output/.
- Distinguish between confirmed findings and items that still need my input.
```

## Recommended process

1. **Decide what data to capture**
   - Choose which accounts to include: checking, savings, credit cards, AmEx, loans, etc.
   - Decide whether you want a household-wide view or only part of your finances.
   - Decide which questions matter most: surplus, category creep, subscriptions, debt payoff, seasonal spikes, advisor-ready outputs.
   - Best case: 24-36 months of history. Minimum useful history: 12 months.

2. **Fetch the exports**
   - Export CSVs from your bank or budgeting tools and place them in `data/`.
   - Include every account that represents real spending if you want a complete picture.
   - If you want debt analysis, also gather current balances, APRs, and minimum payments if they are not in the exports.

3. **Configure and run moneymap locally**
   - Have Claude Code / OMP update `moneymap.yaml`.
   - Run `moneymap run --step import` first if you want to validate loading/categorization before the full pipeline.
   - Then run `moneymap run`.

4. **Resolve gaps before trusting conclusions**
   - Fix uncategorized merchants.
   - Check for missing account exports, filtered transfers, refunds, or duplicate rows.
   - Add overrides for structurally volatile categories like taxes, cash, or one-time repairs.
   - Treat behavior-driven recurring spend differently from fixed subscriptions.

5. **Review findings and next actions**
   - Start with what the data supports confidently.
   - Separate open questions that still need your confirmation.
   - Decide whether to improve rules, add overrides, rerun with better exports, or share advisor-ready outputs.

When your files are in place, have Claude Code / OMP run `moneymap run` locally.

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