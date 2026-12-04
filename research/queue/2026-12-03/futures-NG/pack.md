# Natural gas (Henry Hub) (NG=F) — futures/commercials_max_long
*Pack built 2026-12-03 after the close. Risk-free 4.21%. Screen score 0.90.*

## Why it was flagged
bullish: commercial net 16.2% of OI (100% percentile of 156w); roll yield 181%/yr (backwardation)

**Screen metrics**
```
cot_percentile: 1
roll_yield: 1.806
bias: bullish
term: [{'contract': 'NGF27.NYM', 'approx_expiry': datetime.date(2027, 1, 15), 'price': 3.6619999408721924}, {'contract': 'NGG27.NYM', 'approx_expiry': datetime.date(2027, 2, 15), 'price': 3.174999952316284}, {'contract': 'NGH27.NYM', 'approx_expiry': datetime.date(2027, 3, 15), 'price': 2.4210000038146973
cot_last: {'date': datetime.date(2026, 11, 24), 'comm_net': 253974, 'spec_net': -257475, 'open_interest_all': 1570129}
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
