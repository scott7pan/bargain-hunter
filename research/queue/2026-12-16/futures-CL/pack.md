# WTI crude oil (CL=F) — futures/commercials_max_long
*Pack built 2026-12-16 after the close. Risk-free 4.28%. Screen score 0.90.*

## Why it was flagged
bullish: commercial net -2.2% of OI (100% percentile of 156w); roll yield 7%/yr (backwardation)

**Screen metrics**
```
cot_percentile: 1
roll_yield: 0.06711
bias: bullish
term: [{'contract': 'CLF27.NYM', 'approx_expiry': datetime.date(2027, 1, 15), 'price': 79.4000015258789}, {'contract': 'CLG27.NYM', 'approx_expiry': datetime.date(2027, 2, 15), 'price': 78.94999694824219}, {'contract': 'CLH27.NYM', 'approx_expiry': datetime.date(2027, 3, 15), 'price': 78.41999816894531}, 
cot_last: {'date': datetime.date(2026, 12, 14), 'comm_net': -39708, 'spec_net': 32008, 'open_interest_all': 1846367}
```

## Futures data
Use the IBKR connector (search_futures + get_price_snapshot) for the live term structure, and options on futures if a defined-risk expression is better.

## Questions to answer
- Supply/demand drivers behind the positioning extreme (weather, inventories, policy, USD).
- Term structure: carry earned or paid over the holding period; which contract month to use.
- Size with defined risk: futures vs options on futures vs an ETF proxy; margin and stop level.
- Apply research/RUBRIC.md (thesis test, value-trap checks, sustained vs peak-and-fade).

## Instruments the screen suggests
future
