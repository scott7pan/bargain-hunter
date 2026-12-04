# Learnings

One line per durable lesson (recurring false positive, data quirk, pattern that worked).
The research agent appends here; review monthly and fold good ones into config.yaml or RUBRIC.md.

- 2026-12-03: funds/nav_discount uses quarter-end NAV; funds that publish monthly NAV (e.g. CCIF, 8-K) can be far lower - check latest monthly NAV before flagging.
- 2026-12-03: futures roll_yield reads the normal NG winter->shoulder seasonal curve (Jan > Mar) as backwardation; deseasonalize (compare same month next year) before flagging.
- 2026-12-03: growth screen flags names whose FY1 consensus is a huge one-off loss (BUR YPF write-down) as "forward cheap / revisions up"; exclude when FY1 EPS < 0 and |FY1| >> FY0.
- 2026-12-03: value/net_cash ignores contingent consideration and pending cash acquisitions (CRMD); compare with total liabilities.
- 2026-12-03: IBKR option quotes before the US open have very wide spreads and no valid IV; pull chains during regular hours or fall back to stock-only.

## From the independent review (4 Dec 2026), now fixed in code
- Growth y/y on a negative base produced -1547% (BUR): growth rates now need both quarters positive.
- XBRL frames never contain a fiscal Q4, so the 'latest quarter' was stale after every 10-K (MU): Q4 is now derived from the 10-K total.
- EPS CAGR from a tiny base (AAOI 383%, PEG 0.03): the base must be at least 1% of the price; PEG caps growth at 50%.
- Net cash can hide converts and notes (TDOC): more debt tags, and the net-cash archetype needs positive NCAV.
- A zero share count is a tagging error (DAC): treated as missing.
- Fund-discount screen produced crypto ETFs and SPAC rights priced against trust value: module out of scope.
- Pre-market IBKR option quotes are junk: use the pack's chain.csv (the value command finds it).
- Yahoo prices are adjusted for later splits: replays must undo splits after the window (CVNA-2020 was 1/5 of real).
- 'plan of liquidation' in an 8-K matched non-liquidations (MARA): 8-Ks now need the full liquidation phrase.
