# Replay: Intel Corporation (INTC), 2025-07-01 to 2026-05-29


Prices: yahoo. Window return 402%; low $19.31 on 2025-08-01; peak $129.44 on 2026-05-11.

Only facts filed by each day are used. 'live' = what the nightly scan does today; 'proposed' = candidate rules not yet in the scan.

| Signal | Kind | First on | Close | Next open | Next open to window end | 6m | 12m | Detail |
|---|---|---|---|---|---|---|---|---|
| universe:in_universe | live | 2025-07-01 | $22.85 | $22.53 | 409% | 66% | 434% |  |
| proposed:simplification_event | proposed | 2025-07-24 | $22.63 | $20.68 | 455% | 118% | 343% | 10-Q https://www.sec.gov/Archives/edgar/data/50863/000005086325000109/intc-20250628.htm |
| events:litigation | live | 2025-08-25 | $24.55 | $24.58 | 367% | 91% | 259% | 8-K https://www.sec.gov/Archives/edgar/data/50863/000005086325000129/a08222025formex101stockand.htm |
| forced_selling:post_earnings_drop | live | 2026-01-23 | $45.07 | $44.28 | 159% | 107% | n/a | -17% on 2026-01-23 |

## Episodes

- **universe:in_universe** (230 days): 2025-07-01 to 2026-05-29
- **proposed:simplification_event** (7 days): 2025-07-24, 2025-08-25, 2025-09-15, 2026-01-22 to 2026-01-23, 2026-04-23 to 2026-04-24
- **events:litigation** (2 days): 2025-08-25, 2026-04-30
- **forced_selling:post_earnings_drop** (3 days): 2026-01-23 to 2026-01-27

## Monthly state

| Month | Close | Market cap | $ vol 20d | In universe | Below 1y high | On |
|---|---|---|---|---|---|---|
| 2025-07 | $22.85 | $99.7B | $1.8B | yes | 34% | universe:in_universe |
| 2025-08 | $19.31 | $84.5B | $1.6B | yes | 37% | universe:in_universe |
| 2025-09 | $24.21 | $106.0B | $2.4B | yes | 12% | universe:in_universe |
| 2025-10 | $35.94 | $157.3B | $2.9B | yes | 0% | universe:in_universe |
| 2025-11 | $39.50 | $172.9B | $3.9B | yes | 5% | universe:in_universe |
| 2025-12 | $40.01 | $190.8B | $2.9B | yes | 4% | universe:in_universe |
| 2026-01 | $39.38 | $187.8B | $2.3B | yes | 10% | universe:in_universe |
| 2026-02 | $48.81 | $243.8B | $6.4B | yes | 10% | universe:in_universe |
| 2026-03 | $45.50 | $227.3B | $4.1B | yes | 16% | universe:in_universe |
| 2026-04 | $48.03 | $239.9B | $3.6B | yes | 12% | universe:in_universe |
| 2026-05 | $99.62 | $500.7B | $7.8B | yes | 0% | universe:in_universe |

## Open-market insider purchases (Form 4)

| Trade | Filed | Insider | Role | Shares | Price | Value |
|---|---|---|---|---|---|---|
| 2026-01-26 | 2026-01-27 | Zinsner David | EVP, CFO | 5,882 | $42.50 | $250.0k |

## Not replayable

- growth:forward_cheap: needs consensus estimates as they stood on each day (no free history)
- growth:revision_momentum: needs the consensus revision history (no free history)
- value:insider overlay: the live insider feed (CEO/CFO buys) has no history; the replay's proposed insider rule uses EDGAR Form 4s instead
- vol, earnings_move, futures, kalshi: need historical option chains or markets not stored
- funds, dual_class: need NAV or pair data not relevant to single-company cases
