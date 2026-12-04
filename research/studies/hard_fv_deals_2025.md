# Hard-FV deal study: announcements 2025-01-01 to 2026-03-31, priced to 2026-12-04

Deals collected: 344. Outcomes: completed 175, no_deal_value 48, value_mismatch 47, open 22, broken_still_trading 19, delisted_below_value 16, dutch_no_odd_lot 7, tendered 5, no_final_price 2, no_prices_after 2, no_prices 1.

Entry is the next open after the filing. A completed cash deal exits at the cash price; anything else exits at its last close. 'Delisted below value' means the stock stopped trading under 97% of the deal value (a re-cut, a stock deal that lost value, or a parse error). Deals still trading are left out unless they look broken. Dividends are ignored.

## Clean sample: cash-only deals, target's own filing, no CVR, price >= $1, offer within 0.8-1.35x the price
Read this section first: the wider tables below still include parse errors (acquirers read as targets, CVR values left out, stock deals measured unhedged).

| all | deals | completed | broke or fell short | mean | median | worst | annualised (time-weighted) | T-bills | avg days |
|---|---|---|---|---|---|---|---|---|---|
| clean cash deals | 71 | 66 | 5 | -0.6% | 1.3% | -63% | -2.0% | 4.3% | 116 |

| spread_bucket | deals | completed | broke or fell short | mean | median | worst | annualised (time-weighted) | T-bills | avg days |
|---|---|---|---|---|---|---|---|---|---|
| <= 0 | 5 | 4 | 1 | -8.8% | -1.1% | -40% | -18.1% | 4.3% | 178 |
| 0-2% | 40 | 40 | 0 | 1.1% | 1.1% | 0% | 5.5% | 4.3% | 76 |
| 2-5% | 20 | 20 | 0 | 3.2% | 3.1% | 2% | 8.1% | 4.3% | 145 |
| 5-10% | 5 | 2 | 3 | -16.6% | 0.2% | -63% | -26.9% | 4.3% | 226 |
| 10-20% | 1 | 0 | 1 | -26.9% | -26.9% | -27% | -36.8% | 4.3% | 267 |

| screen_rule | deals | completed | broke or fell short | mean | median | worst | annualised (time-weighted) | T-bills | avg days |
|---|---|---|---|---|---|---|---|---|---|
| not picked | 59 | 56 | 3 | -0.9% | 1.3% | -63% | -3.0% | 4.3% | 114 |
| picked by the live rule | 12 | 10 | 2 | 1.0% | 3.5% | -27% | 2.9% | 4.3% | 126 |

## All resolved deals (noisy)
| all | deals | completed | broke or fell short | mean | median | worst | annualised (time-weighted) | T-bills | avg days |
|---|---|---|---|---|---|---|---|---|---|
| all | 215 | 180 | 35 | -2.2% | 1.4% | -100% | -5.9% | 4.3% | 133 |

## By deal type
| kind | deals | completed | broke or fell short | mean | median | worst | annualised (time-weighted) | T-bills | avg days |
|---|---|---|---|---|---|---|---|---|---|
| merger | 210 | 175 | 35 | -1.8% | 1.4% | -100% | -5.0% | 4.3% | 135 |
| odd-lot tender | 5 | 5 | 0 | -15.2% | 2.9% | -100% | -180.4% | 4.3% | 31 |

## Mergers by spread at entry
| spread_bucket | deals | completed | broke or fell short | mean | median | worst | annualised (time-weighted) | T-bills | avg days |
|---|---|---|---|---|---|---|---|---|---|
| <= 0 | 46 | 39 | 7 | -9.4% | -4.7% | -92% | -23.9% | 4.3% | 144 |
| 0-2% | 83 | 78 | 5 | 1.4% | 1.1% | -19% | 5.6% | 4.3% | 91 |
| 2-5% | 52 | 47 | 5 | -1.0% | 2.8% | -100% | -2.4% | 4.3% | 145 |
| 5-10% | 17 | 10 | 7 | -1.2% | 5.3% | -63% | -2.7% | 4.3% | 162 |
| 10-20% | 5 | 1 | 4 | 0.7% | 6.9% | -27% | 1.6% | 4.3% | 160 |
| > 20% | 7 | 0 | 7 | -0.3% | 3.4% | -32% | -0.3% | 4.3% | 436 |

## Mergers by consideration
| consideration | deals | completed | broke or fell short | mean | median | worst | annualised (time-weighted) | T-bills | avg days |
|---|---|---|---|---|---|---|---|---|---|
| cash | 171 | 151 | 20 | -3.7% | 1.3% | -100% | -11.1% | 4.3% | 122 |
| cash + stock | 3 | 0 | 3 | -13.3% | -7.7% | -32% | -14.4% | 4.3% | 339 |
| stock | 36 | 24 | 12 | 8.0% | 5.9% | -55% | 16.1% | 4.3% | 181 |

## The live screen's rule (annualised excess over T-bills between 2% and 60%)
| screen_rule | deals | completed | broke or fell short | mean | median | worst | annualised (time-weighted) | T-bills | avg days |
|---|---|---|---|---|---|---|---|---|---|
| not picked | 168 | 143 | 25 | -3.1% | 1.1% | -100% | -8.2% | 4.3% | 135 |
| picked by the live rule | 42 | 32 | 10 | 3.0% | 3.4% | -58% | 8.1% | 4.3% | 134 |

## Ten worst outcomes
| ticker | announced | result | spread at entry | return | days |
|---|---|---|---|---|---|
| WEX | 2025-02-26 | tendered | -6.1% | -100.0% | 30 |
| CRKN | 2025-06-09 | broken_still_trading | 2.9% | -100.0% | 541 |
| SCLX | 2025-08-21 | broken_still_trading | -7.6% | -91.5% | 469 |
| RNA | 2025-10-27 | broken_still_trading | 3.0% | -89.7% | 401 |
| LNSR | 2025-03-24 | broken_still_trading | -1.1% | -70.5% | 619 |
| IMXI | 2025-08-11 | broken_still_trading | 7.3% | -63.2% | 479 |
| HOFV | 2025-05-08 | delisted_below_value | 7.1% | -58.3% | 236 |
| AKYA | 2025-01-10 | delisted_below_value | 2.0% | -54.6% | 175 |
| AZEK | 2025-03-24 | completed | -45.2% | -45.2% | 97 |
| TASK | 2025-05-09 | broken_still_trading | -0.8% | -40.2% | 571 |

