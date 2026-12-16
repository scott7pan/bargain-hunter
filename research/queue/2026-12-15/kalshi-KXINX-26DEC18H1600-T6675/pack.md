# Will the S&P 500 be below 6675 on Dec 18, 2026 at 4pm EST? (_SPX) — kalshi/prob_gap
*Pack built 2026-12-15 after the close. Risk-free 4.27%. Screen score 0.63 — hard fair value.*

## Why it was flagged
Kalshi 6% vs options 20% (-14pt): buy YES on Kalshi

**Screen metrics**
```
kalshi_bid: 0.04
kalshi_ask: 0.08
options_prob: 0.2028
gap: -0.1428
strike_type: less
cap: 6675
expiry: 2026-12-18
index_spot: 6893
```

## Questions to answer
- Do settlement definitions match (index level time, rounding)?
- Fees on Kalshi and bid/ask on the option call spread; can you access Kalshi from NL?
- Apply research/RUBRIC.md (thesis test, value-trap checks, sustained vs peak-and-fade).

## Instruments the screen suggests
kalshi_contract, call_vertical
