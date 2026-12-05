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
- 2026-12-04: events deal book takes 'unaffected' price from the first close after the announcement (ULBI $15.61 vs true $6.01; CZR, SYNA same), so downside and implied completion are nonsense; use the close before the first 8-K/SC TO date.
- 2026-12-04: tender expiry in deal terms goes stale after an extension (ULBI 3 Dec -> 30 Dec); annualised returns over a past date are artifacts - re-read the latest SC TO-T/A.
- 2026-12-04: value engine can rank a delayed-quote call spread with negative entry cost (CZR 33/34C) as best_structure; reject structures with entry_cost <= 0.
- 2026-12-04: the last bar in prices.csv can be corrupt (TPC close 15.52, fractional volume vs true 98.22); reject a >50% one-day move with fractional volume unless a second source confirms.
- 2026-12-04: foreign filers without XBRL (20-F/6-K: ODD, BILI, TOYO) get net_cash=0/debt=0 placeholders, so EV=market cap; mark missing and keep them out of value/FCF-yield screens.
- 2026-12-04: drawdown_5y can overstate the fall from the high (NUTX "98% below 5y high" while +33% over 1y); cross-check against the 52w high.
- 2026-12-04: litigation/deal packs quote an older 8-K (IMXI 12 Nov termination, not the 20 Nov 8-K / 24 Nov suit); excerpt the newest 8-K and the merger agreement remedies/fee sections.
- 2026-12-04: Substack newsletter sweep failed: web fetch of substack.com/api/v1/user/<handle>/public_profile needs a permission approval that an unattended run cannot give; pre-approve the domain or move the sweep.
