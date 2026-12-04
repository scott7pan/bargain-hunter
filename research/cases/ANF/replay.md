# Replay: Abercrombie & Fitch Co. (ANF), 2022-09-01 to 2024-06-28


Prices: yahoo. Window return 1052%; low $15.05 on 2022-09-15; peak $192.34 on 2024-06-12.

Only facts filed by each day are used. 'live' = what the nightly scan does today; 'proposed' = candidate rules not yet in the scan.

| Signal | Kind | First on | Close | Next open | Next open to window end | 6m | 12m | Detail |
|---|---|---|---|---|---|---|---|---|
| universe:in_universe | live | 2022-09-01 | $15.44 | $15.67 | 1035% | 77% | 250% |  |
| value:cheap_cash_generator | live | 2022-09-01 | $15.44 | $15.67 | 1035% | 77% | 250% | cheap cash generator: FCF yield 23%, EV/EBIT 1.8 |
| forced_selling:tax_loss | live | 2022-11-01 | $17.74 | $17.59 | 911% | 24% | 260% | -49% YTD |
| proposed:simplification_event | proposed | 2023-03-27 | $25.20 | $25.33 | 602% | 109% | 379% | 10-K https://www.sec.gov/Archives/edgar/data/1018840/000101884023000011/anf-20230128.htm |
| events:litigation | live | 2023-06-14 | $35.59 | $35.10 | 407% | 139% | 430% | 8-K https://www.sec.gov/Archives/edgar/data/1018840/000101884023000071/a06-14x2023exhibit101.htm |
| growth:acceleration | live | 2023-09-01 | $54.50 | $54.14 | 228% | 158% | 158% | revenue y/y 16% (accel +13%) |

## Episodes

- **universe:in_universe** (458 days): 2022-09-01 to 2024-06-28
- **value:cheap_cash_generator** (141 days): 2022-09-01 to 2023-03-24
- **forced_selling:tax_loss** (15 days): 2022-11-01 to 2022-11-21
- **proposed:simplification_event** (2 days): 2023-03-27, 2024-03-13
- **events:litigation** (1 days): 2023-06-14
- **growth:acceleration** (144 days): 2023-09-01 to 2024-03-28

## Monthly state

| Month | Close | Market cap | $ vol 20d | In universe | Below 1y high | On |
|---|---|---|---|---|---|---|
| 2022-09 | $15.44 | $778.9M | $38.9M | yes | 68% | universe:in_universe, value:cheap_cash_generator |
| 2022-10 | $15.67 | $774.9M | $31.0M | yes | 67% | universe:in_universe, value:cheap_cash_generator |
| 2022-11 | $17.74 | $877.3M | $25.2M | yes | 63% | forced_selling:tax_loss, universe:in_universe, value:cheap_cash_generator |
| 2022-12 | $23.88 | $1.2B | $33.3M | yes | 42% | universe:in_universe, value:cheap_cash_generator |
| 2023-01 | $23.60 | $1.2B | $28.4M | yes | 42% | universe:in_universe, value:cheap_cash_generator |
| 2023-02 | $29.23 | $1.4B | $48.0M | yes | 29% | universe:in_universe, value:cheap_cash_generator |
| 2023-03 | $29.23 | $1.4B | $44.5M | yes | 21% | universe:in_universe, value:cheap_cash_generator |
| 2023-04 | $27.90 | $1.4B | $39.7M | yes | 25% | universe:in_universe |
| 2023-05 | $23.30 | $1.1B | $31.3M | yes | 36% | universe:in_universe |
| 2023-06 | $30.31 | $1.5B | $39.1M | yes | 3% | universe:in_universe |
| 2023-07 | $37.29 | $1.9B | $54.9M | yes | 1% | universe:in_universe |
| 2023-08 | $39.50 | $2.0B | $63.3M | yes | 1% | universe:in_universe |
| 2023-09 | $54.50 | $2.7B | $76.4M | yes | 0% | growth:acceleration, universe:in_universe |
| 2023-10 | $58.31 | $2.9B | $82.3M | yes | 0% | growth:acceleration, universe:in_universe |
| 2023-11 | $62.13 | $3.1B | $87.8M | yes | 2% | growth:acceleration, universe:in_universe |
| 2023-12 | $77.88 | $3.9B | $109.2M | yes | 0% | growth:acceleration, universe:in_universe |
| 2024-01 | $90.96 | $4.6B | $114.7M | yes | 2% | growth:acceleration, universe:in_universe |
| 2024-02 | $106.58 | $5.4B | $136.2M | yes | 0% | growth:acceleration, universe:in_universe |
| 2024-03 | $131.37 | $6.6B | $158.3M | yes | 0% | growth:acceleration, universe:in_universe |
| 2024-04 | $131.84 | $6.7B | $226.5M | yes | 6% | universe:in_universe |
| 2024-05 | $120.41 | $6.1B | $141.1M | yes | 14% | universe:in_universe |
| 2024-06 | $175.66 | $9.0B | $183.0M | yes | 7% | universe:in_universe |

## Not replayable

- growth:forward_cheap: needs consensus estimates as they stood on each day (no free history)
- growth:revision_momentum: needs the consensus revision history (no free history)
- value:insider overlay: the live insider feed (CEO/CFO buys) has no history; the replay's proposed insider rule uses EDGAR Form 4s instead
- vol, earnings_move, futures, kalshi: need historical option chains or markets not stored
- funds, dual_class: need NAV or pair data not relevant to single-company cases
