# Replay: FEDNAT HOLDING COMPANY (FNHC), 2022-01-03 to 2022-12-30


Prices: tiingo (FNHCQ). Window return -99%; low $0.01 on 2022-12-02; peak $1.52 on 2022-01-04.

Only facts filed by each day are used. 'live' = what the nightly scan does today; 'proposed' = candidate rules not yet in the scan.

| Signal | Kind | First on | Close | Next open | Next open to window end | 6m | 12m | Detail |
|---|---|---|---|---|---|---|---|---|
| proposed:simplification_event | proposed | 2022-03-03 | $1.06 | $1.18 | -99% | -75% | -100% | 8-K https://www.sec.gov/Archives/edgar/data/1069996/000106999622000006/fnhcq4-2021pressrelease.htm |
| info:13D_filed | info | 2022-04-06 | $1.21 | $1.21 | -99% | -83% | -100% | SC 13D/A https://www.sec.gov/Archives/edgar/data/1069996/000149315222009223/formsc13da.htm |
| events:litigation | live | 2022-05-24 | $0.35 | $0.36 | -97% | -95% | -100% | 8-K https://www.sec.gov/Archives/edgar/data/1069996/000106999622000063/stockinvestmentsubscript.htm |

## Episodes

- **proposed:simplification_event** (10 days): 2022-03-03, 2022-04-21 to 2022-05-09, 2022-05-18 to 2022-05-24, 2022-07-06, 2022-09-23, 2022-12-12
- **info:13D_filed** (2 days): 2022-04-06, 2022-05-25
- **events:litigation** (1 days): 2022-05-24

## Monthly state

| Month | Close | Market cap | $ vol 20d | In universe | Below 1y high | On |
|---|---|---|---|---|---|---|
| 2022-01 | $1.51 | $26.3M | $185.8k | no | 83% |  |
| 2022-02 | $1.44 | $25.1M | $103.5k | no | 83% |  |
| 2022-03 | $1.18 | $20.6M | $66.4k | no | 83% |  |
| 2022-04 | $1.33 | $23.2M | $49.9k | no | 75% |  |
| 2022-05 | $0.43 | $7.5M | $71.2k | no | 92% |  |
| 2022-06 | $0.42 | $7.4M | $58.6k | no | 91% |  |
| 2022-07 | $0.36 | $6.3M | $72.6k | no | 91% |  |
| 2022-08 | $0.35 | $6.1M | $42.4k | no | 89% |  |
| 2022-09 | $0.30 | $5.2M | $48.0k | no | 89% |  |
| 2022-10 | $0.47 | $8.2M | $29.7k | no | 83% |  |
| 2022-11 | $0.31 | $5.5M | $1.8M | no | 89% |  |
| 2022-12 | $0.01 | $192.7k | $1.2k | no | 99% |  |

## Not replayable

- growth:forward_cheap: needs consensus estimates as they stood on each day (no free history)
- growth:revision_momentum: needs the consensus revision history (no free history)
- value:insider overlay: the live insider feed (CEO/CFO buys) has no history; the replay's proposed insider rule uses EDGAR Form 4s instead
- vol, earnings_move, futures, kalshi: need historical option chains or markets not stored
- funds, dual_class: need NAV or pair data not relevant to single-company cases
