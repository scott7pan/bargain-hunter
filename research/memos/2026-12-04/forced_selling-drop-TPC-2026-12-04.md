# TUTOR PERINI CORP (TPC) — forced_selling/sharp_drop
*Research 2026-12-04 queue, run 2026-12-05 (pre-open). Research for Keji's review, not a trade instruction.*

**Verdict: PASS (screen artifact), conviction 1.**

The pack says TPC fell 84% on 2026-12-04 to $15.52. IBKR shows a normal day: open 95.99, close **98.22** (prior close 97.90), and the whole month from 5 Nov to 4 Dec traded between $81.85 and $101.34 (IBKR daily history, conid 60037751). IBKR also lists a $0.09 dividend, ex-date 19 Nov, paid 3 Dec. Nothing points to a split or a ticker change.

The error is in the pack's `prices.csv`. Every row through 2026-12-03 matches IBKR (97.90 close). The 2026-12-04 row reads O/H/L/C 15.61/15.71/15.41/15.52 with a fractional volume (289,840.26). The fractional volume suggests it came from a different source or instrument than the earlier Yahoo-style rows, which all have whole-number volumes. Every downstream metric uses that bar: market cap $815.9M (the real figure is about $5.2B at 52.6M shares), FCF yield 70%, EV/EBIT 0.3, and the 1-month, 3-month and YTD returns.

At $98 the stock has quadrupled from 2024 levels. It is not a forced-selling idea, and no valuation was run.

**Data checked:** IBKR snapshot and 1-month history (live); pack prices.csv (delayed). No fundamental research was done.
