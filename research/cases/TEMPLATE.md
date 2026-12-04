# <Company> (<TICKER>): <start> to <end>

**One line:** what happened, the size of the move, and the single most important driver.

## What happened

Five to ten lines. The situation before the move, the turning points, the outcome. Every figure
from a filing or a cited source; mark anything unverified.

## What was knowable, and when

| Date | Price | What became public | Where (filing / source) |
|---|---|---|---|

Use the replay's filing dates, Form 4s and event hits, plus your own research. The question for
each row: could a careful reader of public filings have known this on this day?

## What our scan did (from replay.md)

- **Live signals:** which fired, first date and price, how much of the move was left (peak / price).
  If none fired, say exactly which condition blocked each relevant screen (size floor, annual data,
  missing tag, revenue filter...).
- **Proposed rules:** which fired, first date and price.
- **Universe:** when the stock was inside the size/liquidity floor.

## Lookalikes

What the rule that fired also flagged that day, and how those names did (replay.md "Lookalikes").
Name one lookalike that failed and why it differed from this case, if the data allows. Note the
survivorship gap.

## What would have caught it earlier

Concrete, testable conditions only: the filing, tag, ratio or event and its threshold, and the date
it would have fired. Separate what a screen can see from what only research would have seen.

## Rules to log in FIXES.md

For each: `rule id`, definition, data source, the date and price it would have fired here, and
your estimate of how often it fires across the market (from the lookalikes where available).
State plainly when a rule only fits this one case.

## Verdict

One paragraph: is this case evidence that the scan is missing something general, or a one-off?
