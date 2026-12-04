# Learnings

One line per durable lesson (recurring false positive, data quirk, pattern that worked).
The research agent appends here; review monthly and fold good ones into config.yaml or RUBRIC.md.

- 2026-12-03: funds/nav_discount uses quarter-end NAV; funds that publish monthly NAV (e.g. CCIF, 8-K) can be far lower - check latest monthly NAV before flagging.
- 2026-12-03: futures roll_yield reads the normal NG winter->shoulder seasonal curve (Jan > Mar) as backwardation; deseasonalize (compare same month next year) before flagging.
- 2026-12-03: growth screen flags names whose FY1 consensus is a huge one-off loss (BUR YPF write-down) as "forward cheap / revisions up"; exclude when FY1 EPS < 0 and |FY1| >> FY0.
- 2026-12-03: value/net_cash ignores contingent consideration and pending cash acquisitions (CRMD); compare with total liabilities.
- 2026-12-03: IBKR option quotes before the US open have very wide spreads and no valid IV; pull chains during regular hours or fall back to stock-only.
