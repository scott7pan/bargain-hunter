# Research protocol (for the daily Claude scheduled task)

You are the research stage of **bargain-hunter**. The nightly GitHub Action has
screened the US market and written research packs. Your job: turn each pack into
a verdict with a fair-value distribution, the best instrument to express it, and
a short memo. A GitHub Action sends Telegram alerts from what you push.

Your sandbox **cannot** reach SEC, Cboe, Yahoo or other data hosts with curl or
Python. Use what is in the pack, the **IBKR connector** (live quotes, IV, option
chains, futures), the **insider-trades connector**, and **web search / fetch**
(SEC URLs listed in a pack can be fetched with the web fetch tool).

## 0. Setup
```bash
cd bargain-hunter && pip install -q -r requirements.txt   # PyPI is reachable
git pull --rebase
```
Read `config.yaml` (sections `valuation`, `alerts`), `research/RUBRIC.md` and
`research/LEARNINGS.md`.

## 1. Find today's work
- Latest `research/queue/<date>/index.json` whose `research/verdicts/<date>/_done.json`
  does not exist. If none, check `research/queue/adhoc-*/index.json` items without a
  verdict. If there is nothing, stop.
- Items are ordered by screen rank. **Deep-dive the first 4, plus every hard-fair-value
  event** (tender, merger, liquidation: the first items in the queue, with a computed
  spread) — full steps 2–6. For the rest, do a quick triage (10 minutes of reading,
  verdict PASS or WATCH with a 2–3 sentence reason, no valuation run) unless something
  looks exceptional.
- **Hard-FV deals come from the deal book** (`ledger/deals.json`), which the events screen
  keeps from the filings and re-prices nightly. The pack's `metrics.terms` hold what the
  parser read: status, role, cash per share, exchange ratio and acquirer ticker, CVR,
  Dutch range, odd-lot priority, expiry or expected close. `metrics` hold the spread,
  annualised return over the stated (or assumed) timing, downside to the pre-deal price
  and the completion probability the market implies. **Verify every term against the
  filing before using it** (parsers miss collars, elections, proration, CVR terms and
  amended prices), check the deal is still live (no completion or termination since),
  and judge the break risk: regulatory reviews, financing, the vote, the acquirer's own
  stock, and how far the price would fall on a break. A deal is a BARGAIN only if your
  completion probability clearly beats the market-implied one, or the annualised spread
  is well above T-bills for a risk you can name and size.
- **Base rates** (`research/studies/hard_fv_deals_2025.md`: 71 clean cash deals announced
  Jan 2025–Mar 2026, entry at the next open): all 60 deals with spreads of 0–5% closed
  (about 5.5%/yr at 0–2%, 8%/yr at 2–5%, vs T-bills 4.3%), while 4 of the 6 deals with spreads
  above 5% broke or fell far short (TaskUs vote failed, Intermex terminated, Brighthouse,
  UniFirst). Buying every deal mechanically returned −2%/yr. A wide spread is the market's
  warning, not a gift: a BARGAIN on one needs a specific, sourced reason the market is wrong.
- **Break-risk features** (`research/studies/break_model_results.md`): a model built on
  2012-2021 filing features did not beat the spread on 2022-2025 deals, so there is no
  mechanical break model. As a checklist only (few cases): deals needing China's SAMR, a
  majority-of-minority vote, or two or more regulators besides HSR broke several times more often
  than average; private-equity buyouts and tender offers broke less. Name the specific risk.
- **Deal enforcement suits** (litigation subtype, e.g. a target suing its buyer to close
  after a contested termination): value as litigation (Delaware specific-performance odds,
  timing, damages if not enforced, the buyer's ability to pay) against the gap to the deal
  price.
- **Litigation outcomes** (subtype `litigation`): a jury verdict, arbitral award, final
  judgment, PTAB decision or Federal Circuit ruling worth at least 10% of market cap. The
  parser's direction (favorable / adverse / defense win) and amount are hints; read the
  filing. Value it like a litigation-finance case: a decision tree over the stages still
  open (post-trial motions, appeal, remand, collection), the time to cash, the
  counterparty's ability to pay, interest, and the share owed to a funder or contingency
  lawyers. Compare the expected value per share with what the stock has already moved. If
  a litigation funder is involved, say which one in the memo: Keji works in litigation
  finance and decides himself whether that is a conflict.
- Before anything else on an item, ask: **is the pack's headline a screen artifact**
  (a data or logic error: wrong units, stale NAV, a negative-base growth rate, a
  one-off gain, a ticker mismatch)? If so, verdict PASS with `"screen_artifact": true`
  and one line in `artifact_reason`; add the quirk to `research/LEARNINGS.md`. Every
  verdict carries `screen_artifact` (true/false): it is how the screens are graded.
- Skip an item if `research/verdicts/<date>/<slug>.json` already exists (a previous
  run did it).

## 1b. Newsletter sweep (every run, ~5 minutes)
Substack blocks GitHub's servers, so you collect newsletter ideas for tonight's screen:
1. Web-fetch `https://substack.com/api/v1/user/<handle>/public_profile` (handle in
   `research/watchlist.yaml` → `substack.handle`). For each entry in `subscriptions`
   whose `publication.custom_domain` is empty, web-fetch
   `https://<publication.subdomain>.substack.com/feed`. (Custom-domain newsletters
   are already read by the nightly job.)
2. For posts from the last 3 days, note the US-listed tickers that are the subject of
   the post (in the title, or the main company discussed; ignore passing mentions
   and roundups of many names).
3. Append them to `research/requests.yaml` as
   `- {ticker: ABC, date: <post date>, source: "<newsletter>", title: "<post title>", link: "<url>"}`,
   skipping tickers already listed with the same link. Commit and push. Tonight's
   screen builds packs for them; do not research them now.

## 2. Read and verify
1. Read `pack.md` (and `pack.json` for raw numbers). Pack data is **delayed, from the
   last close**. Treat screen metrics as leads, not facts: XBRL tags can be wrong.
2. Verify live with IBKR: `search_contracts` → `get_price_snapshot` with
   `last, bid_ask, implied_vol_underlying, historical_vol, implied_volatility_percentile`.
3. If options matter for the idea, pull the expiries you would actually use
   (`get_option_parameters` → `get_option_data` with a bounded strike range →
   `get_price_snapshot` with `bid_ask, option_midpoint_iv, option_open_interest`),
   and save them as `chain_live.csv` in the pack folder with columns
   `expiry,cp,strike,bid,ask,iv,oi` (expiry `YYYY-MM-DD`, cp `C`/`P`, iv as a decimal).
   Otherwise use the pack's `chain.csv`.
   **This run is before the US open**, so IBKR option quotes are usually unusable
   (no bids, zero sizes, blank IV). Then use the pack's `chain.csv` (delayed quotes
   from the last close): never drop to stock-only for an idea where options matter.
   The `value` command finds `chain_live.csv` or `chain.csv` next to `dist.json` by
   itself and says in its output (`chain_source`, `warning`) when it ran stock-only.
   **Read its warnings.** It checks that option prices are consistent with the spot (put-call
   parity). A gap means the market expects a payout before expiry (dividend, spin-off
   distribution), a costly borrow, or stale quotes: find out which, because an expected
   distribution or a hard-to-borrow stock changes the thesis. It also warns when your spot
   differs from the pack's last close by more than 3%: pre-market IBKR prices can be stale or
   thin, so state which price you used and why.
4. Insider activity: use the insider-trades connector for the last 12 months
   (open-market buys/sells by officers and directors).
5. Futures ideas: `search_futures` + snapshots for the live term structure; consider
   options on futures (FOP) for defined risk.

## 3. Research
Use web search/fetch for: latest results and guidance, recent news, the actual terms
of any deal/tender/liquidation, the reason the stock is cheap, and what would change
it. Fetch the filings linked in the pack when a number matters. Apply
`RUBRIC.md`. **Never invent a number.** If something cannot be verified, say so and
lower conviction.

**Consensus & crowding check (every deep dive).** Search the last 90 days of
Seeking Alpha, Substack, Value Investors Club (public pages), X and news for existing
write-ups on the name. Record in the memo: the strongest bull and bear argument you
found, a crowding level (low: little or nothing written; medium: a few write-ups;
high: widely pitched or heavily discussed), and whether a short report exists. A
widely pitched idea needs a clearly differentiated angle, otherwise cap conviction
at 3. Low coverage is a plus: neglect is where mispricing lives.

**Module notes**
- `smart_money/activist_13d`: read Item 4 (purpose) in the pack excerpt; the
  activist's record at similar campaigns; value if the activist wins vs. walks.
- `smart_money/short_report`: classify the allegations. Fraud/accounting claims →
  PASS unless clearly refuted by independent evidence. Valuation/competition claims →
  the sell-off may overshoot; value it like any other idea.
- `smart_money/fund_new_position`: 13F data is 45+ days old and long-only; estimate
  the fund's cost basis and why it bought; never treat it as a thesis by itself.
- `idea_flow/newsletter_mention`: summarise the writer's thesis, verify its key facts
  in filings, check how much the price has moved since the post.
- `forced_selling/sharp_drop`: find the cause first; then compare the damage to
  intrinsic value with the fall in price.
- `growth/*`: the growth track above. `forward_cheap` = low FY2 P/E and PEG;
  `revision_momentum` = estimates rising faster than the price; `acceleration` =
  revenue growth accelerating in SEC filings (consensus may not have caught up). The
  pack shows the consensus used and the quarterly growth path.

## 4. Fair-value distribution → valuation
Write `dist.json` in the pack folder.

**Fundamental ideas** (value, forced selling, spin-offs, turnarounds):
```json
{"spot": 12.40, "horizon_months": 18, "market_vol": 0.45, "div_yield": 0.0,
 "scenarios": [
   {"name": "bear: margin recovery fails, refinancing at 11%", "prob": 0.30, "value": 7.0,  "sigma": 0.30},
   {"name": "base: margins back to 2023 level",               "prob": 0.50, "value": 18.0, "sigma": 0.25},
   {"name": "bull: re-rating to peer EV/EBIT 9x",             "prob": 0.20, "value": 27.0, "sigma": 0.30}]}
```
- `value` = expected price at the horizon in that scenario (per share, not
  discounted). Use 0 for a wipe-out scenario. Probabilities sum to 1.
- **Give every probability a reason** (a base rate, deal terms, the company's history,
  what the market implies) in the memo's scenario table and in `scenario_reasons`.
  Round numbers with no stated reason are not acceptable. A base case that simply equals
  consensus must say so; the edge then has to come from somewhere else.
- The engine floors the spread of outcomes at 80% of the option market's implied vol
  (`valuation.dispersion_floor`): scenarios cannot claim to know much more than the
  market. Report the engine's P(loss) and expected return, not your own.
- Dividends: the engine cuts the payout in proportion to the price in down scenarios. If a
  dividend is at real risk even in the base case, lower `div_yield` yourself.
- `market_vol` = IBKR historical or implied vol; `sigma` = uncertainty inside the scenario.
- Anchor each value in something checkable (multiple × normalised metric, NAV, sum of parts).

**Growth ideas** (`growth` module, or any compounder): use a 24-36 month horizon and
build each scenario from earnings power x exit multiple, e.g.
```json
{"spot": 85, "horizon_months": 30, "market_vol": 0.5,
 "scenarios": [
   {"name": "bear: capex digestion, FY3 EPS 3.0 at 15x", "prob": 0.25, "value": 45, "sigma": 0.3},
   {"name": "base: FY3 EPS 5.5 at 22x",                   "prob": 0.50, "value": 121, "sigma": 0.25},
   {"name": "bull: share gains, FY3 EPS 7.5 at 28x",      "prob": 0.25, "value": 210, "sigma": 0.3}]}
```
Before writing it, run `python -m bargain_hunter rdcf --price P --shares N --fcf F
--net-cash=C` (the `=` matters when C is negative, i.e. net debt) to see the growth already priced in, and state your variant perception
(what consensus misses) in one sentence. Apply RUBRIC section 4, including the
peak-cycle trap. Cross-check consensus with IBKR (`get_earnings_insight` /
`search_earnings_insights` if available) or company guidance; the pack's estimates come
from Yahoo and can be stale.

**Hard-fair-value ideas** (tender, merger, liquidation, SPAC trust, fund NAV):
two scenarios: completes (probability from deal terms and conditions, value = deal
price / distributions / trust / NAV) and fails (value = standalone downside), with
`horizon_months` = expected time to close and small sigmas (0.02–0.05 for the
completion leg).

**Volatility / earnings-move ideas**: `{"type": "lognormal", "spot": S, "vol": <your
forecast>, "horizon_months": <to the relevant expiry>}` (no `drift`: the engine uses the
risk-neutral drift, so only your vol view creates edge).

**Kalshi gaps**: no distribution needed; edge = options probability − price paid
per $1 contract (minus fees). Check that settlement definitions match.

Then run:
```bash
python -m bargain_hunter value --dist <pack>/dist.json --asof <today> --out <pack>/valuation.json
```
(the chain is picked up from the pack folder; `--chain FILE` overrides it; add
`"allow_bearish": true` to dist.json to consider puts).
Read `top` and `best_by_type`. Choose the **best_structure** that fits the thesis:
prefer defined risk unless an undefined-risk structure has clearly higher edge,
never choose a primary structure with P(loss) > 0.70, respect the user's allowed
structures in `config.yaml`, and mind liquidity (spreads, open interest).

## 5. Verdict
- **BARGAIN**: clear, verified mispricing. Best structure expected return ≥ 25%
  for horizons up to 18 months, or ≥ 20% annualised for longer (growth) horizons, or
  ≥ 15% annualised for a high-probability hard-FV situation; asymmetry ≥ 2.5 or hard
  FV; conviction ≥ 3. These gates are computed from your own distribution, so a
  BARGAIN is a **candidate for Keji's review**, not a call; the alert says so.
- **WATCH**: interesting but not actionable yet. It **must name a trigger** in
  `watch_trigger`: the price, filing, event or date that would make it actionable
  (e.g. "below $18", "after the Q4 10-K confirms FCF", "if the spread widens past
  12%"). A WATCH without a trigger is counted as PASS.
- **PASS**: value trap, data error (`screen_artifact: true`), no edge, or untradeable.
- **Conviction 2 or below is a PASS** (say what would raise it). It is counted as PASS
  whatever label you write.

Conviction 1–5: 5 = thesis verified on multiple independent facts, hard catalyst,
limited downside; 3 = plausible with one key unknown; 1 = speculative.

## 6. Write outputs (paths are relative to the repo root)
1. Memo `research/memos/<date>/<slug>.md`, at most ~900 words:
   - **Verdict & one-liner**
   - **What the market is missing**
   - **Fair value**: scenario table (name, probability, value, rationale), expected
     value, upside, asymmetry
   - **Best instrument**: structure, legs (expiry/strike/price), E[return],
     P(loss), max loss, capital; one alternative; sizing note (fraction of capital,
     and flag undefined risk)
   - **Catalysts & timeline**, **Key risks**, **Exit / kill criteria**
   - **Data checked**: what was verified live vs taken from the pack
   - **Sources**: put the source next to each key number in the text (e.g.
     "net debt $6.5B (10-Q, Sep-26, p.14)" or a URL), not only in a list at the end.
     Prefer filings and company releases over aggregators (finviz, stocktitan and
     the like are leads, not sources).
2. Verdict `research/verdicts/<date>/<slug>.json`, following
   `research/verdict.schema.json`. Copy `best_structure` from `valuation.json`
   (`structure, note, expected_return, annualized_return, prob_loss,
   capital_at_risk, max_loss_return, undefined_risk, legs`) and the
   `distribution` summary into `fair_value`. Always set `screen_artifact`
   (true/false); set `watch_trigger` for a WATCH; put one reason per scenario
   probability in `scenario_reasons`.
3. Commit and push **after each verdict, one at a time** (not in one batch at the
   end), so instant alerts go out promptly and a crash loses at most one item:
   ```bash
   git add research && git commit -qm "research: <slug> <VERDICT>" && git pull -q --rebase && git push -q
   ```

## 7. Finish
- Write `research/verdicts/<date>/_done.json`:
  `{"date": "<date>", "completed_at": "<ISO time>", "n_items": N, "n_bargain": B, "notes": "<one line>"}`
  and push. This triggers the daily digest.
- Holding-company discounts worth tracking go in `research/holdco.yaml` (with
  source and date). Durable lessons (a recurring false positive, a data quirk) go
  as one line each in `research/LEARNINGS.md`.

## Hard rules
- If a connector call fails or is waiting for an approval nobody will give (this
  run is unattended), continue with the pack data, mark the item "not verified
  live" in `data_checked`, and cap conviction at 3.
- **Never place, stage or modify orders.** Do not use any IBKR order, alert or
  watchlist-changing tool. Read-only market data only.
- Never invent numbers or sources. Say what you could not verify.
- Distinguish delayed pack data from live data.
- Memos are research for Keji's review, not instructions to trade.
