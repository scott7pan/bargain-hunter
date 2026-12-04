# Fixes ledger

Rules proposed by case studies, with the evidence for and against. The case worker adds cases and
proposes rules; **only Keji accepts a rule**. An accepted rule gets built into the nightly scan in
an interactive session, and a regression line goes into `expectations.yaml` so later changes
cannot silently lose the catch.

Status: `proposed` → `under test` (in the replay engine, collecting cases) → `accepted` (by Keji)
→ `built` (in the nightly scan) | `rejected`.

Bar for acceptance: two or more supporting cases, and lookalike precision that beats SPY over
12 months after allowing for the survivorship gap. A single strong case plus clear logic can be
enough, but say so.

| ID | Rule | Status | Supporting cases | Counter-cases | Precision (lookalikes) | Notes |
|---|---|---|---|---|---|---|
| F1 | `quarterly_inflection`: latest quarter's continuing-ops profit turned positive or doubled y/y, and annualised it is ≥ 15% of market cap; fires on the 10-Q/10-K filing day | under test | ACIC (fired 19 May 2023 at $5.73, the 10-Q date; the 8-K came 4 days earlier) | | First four fire days, 12m median vs SPY: ACIC 27% vs 29%, CVNA 13% vs 34%, BTU -4% vs -7%, DAC 2% vs -5%. No edge on its own so far. | Continuing ops first so disposal gains don't count. One-quarter annualisation is risky for seasonal or catastrophe-exposed businesses; the memo must check. **Review 4 Dec 2026:** both early supporting fires were one-off gains in the figures the machine could see (ACIC annualised P/E 0.2, DAC 0.9), so F1 has no clean supporting case yet; precision figures are an upper bound (see F9). |
| F2 | `earnings_reversal`: two-session move ≥ 15% around an 8-K 2.02 release while ≥ 50% below the 5-year high | under test | ACIC (fired 3 Mar 2023 at $2.62 on the Q4 print, +45%; again 16 May 2023), CVNA-2023 (5 May 2023 at $8.96) | | not yet measured (lookalikes need 8-K dates for all filers) | A 1-year window misses recoveries already under way (ACIC was only ~20% below its 1-year high by May 2023). |
| F3 | `simplification_event`: 8-K/10-Q/10-K phrases (receivership, deconsolidation, renewal rights, discontinued operations, strategic alternatives, sale of substantially all, wind down, run-off) | under test | ACIC (UPC receivership, Q1 2023) | | not yet measured | Noisy across the market; probably a booster for other signals rather than a standalone trigger. |
| F4 | `insider_buying`: open-market Form 4 buys by any officer or director, ≥ 2 buyers or ≥ $100k by one in 90 days, while ≥ 50% below the 5-year high; standalone candidate | under test | ACIC (Chief Underwriting Officer ~$220k at $3.17 per a press summary; replay to confirm date) | | not yet measured | The live overlay only sees CEO/CFO buys from insider-monitor and only boosts existing candidates. |
| F5 | Financials-aware value metrics: for insurers and banks use continuing-ops ROE and price to tangible book; skip NCAV and EV/EBIT | proposed | ACIC | | n/a | Insurer balance sheets are unclassified, so NCAV is blank and "net cash" is really policyholder float. |
| F6 | Microcap bucket ($20–100M, capped) | parked | ACIC (Nov 2022 entry) | | n/a | Parked by Keji on 4 Dec 2026: make the ≥ $100M US scan work first. |
| F7 | Cover-page share counts (dei) as a fallback for market cap | built (4 Dec 2026) | (found while building the replay) | | n/a | Filers without the balance-sheet share tag were silently missing from the universe. |
| F8 | Growth prefilter admits profit inflection even when revenue shrinks (shrink-to-grow) | proposed | ACIC | | n/a | The growth screen only looks at names with ≥ 15% revenue growth; ACIC's revenue fell as it exited personal lines. Possibly covered by F1. |
| F9 | Point-in-time lookalikes from SEC Financial Statement Data Sets (quarterly zips with filing dates, all filers 2012 on) instead of XBRL frames | proposed | (review 4 Dec 2026) | | n/a | Frames carry later restatements and filers who reported after the fire day, and only current tickers can be priced, so today's precision numbers flatter every rule. Needed before any rule is accepted on lookalike evidence. |
| F10 | Replace hindsight-picked cases with systematic event studies (every filer that met a rule's condition, 2012–2024, with outcomes incl. delistings) | proposed | (review 4 Dec 2026) | | n/a | Case studies measure recall on remembered winners; precision needs the full population. Depends on F9 and delisted prices (Tiingo key added 4 Dec). |
