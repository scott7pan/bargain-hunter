# Bargain Hunter

Nightly scanner for mispriced US instruments: stocks, options, futures and
combinations. It screens the whole market for free, hands a shortlist to a
Claude research task that estimates fair value and the best instrument, and
sends Telegram alerts. Running cost: about $0. GitHub Actions free tier, free data, and
your Claude plan for the research.

Editable lists: `config.yaml` (thresholds, on/off), `research/watchlist.yaml`
(activists, short sellers, funds, Substack), `research/themes.yaml` (growth themes and
value chains), `research/requests.yaml` (tickers to research tonight).

```
22:35 UTC Mon–Fri   GitHub Actions  nightly-screens   free data → 9 screen modules → shortlist → research packs (committed)
~05:20 Amsterdam    Claude task     research          packs → live IBKR check + web research → value distribution
                                                      → `python -m bargain_hunter value` → memo + verdict (pushed)
on push             GitHub Actions  telegram-alerts   instant alerts + daily digest (memos attached)
07:10 UTC           GitHub Actions  watchdog          quant-only digest if research didn't finish
Saturday            GitHub Actions  weekly-scorecard  every alert tracked vs SPY at 1/3/6/12 months
```

## Screen modules (`config.yaml` → `modules`)
Two philosophies run side by side: **cigar butts and special situations** (cheap on
today's numbers or on a hard fair value) and **growth at a fair price** (cheap on the
earnings a business is about to produce).

| module | finds | fair value |
|---|---|---|
| `growth` | growth at a fair price: low FY2 P/E/PEG despite a high trailing P/E, estimates rising faster than the price, accelerating revenue (SEC quarterly), theme exposure (`research/themes.yaml`) | research (2-3y earnings power, reverse DCF) |
| `value` | cheap cash generators, net-cash / net-nets, turnaround inflections | research |
| `vol` | implied vol far from a HAR realised-vol forecast, term inversions, skew extremes | vol forecast |
| `earnings_move` | options-implied earnings move vs the stock's own history (8-K 2.02 dates) | historical moves |
| `events` | odd-lot / Dutch / third-party tenders, mergers (with spread), liquidations, spin-offs, Ch.11 emergence, activist 13Ds | deal terms |
| `funds` | BDCs below NAV, closed-end funds at extreme discounts, SPACs below trust | NAV / trust |
| `dual_class` | share-class spreads (GOOG/GOOGL…) at extreme z-scores, holdco stubs (`research/holdco.yaml`) | look-through |
| `forced_selling` | December tax-loss candidates with healthy FCF, recent spin-offs | research |
| `futures` | CFTC COT commercial-positioning extremes, roll-yield extremes | research |
| `kalshi` | Kalshi S&P/Nasdaq range contracts vs index-options-implied probabilities | options |
| `smart_money` | new 13Ds by watched activists, short-seller reports, new positions in value funds' 13Fs (`research/watchlist.yaml`) | research |
| `idea_flow` | tickers discussed by your Substack newsletters and extra feeds | research |

All ideas are valued the same way. The research produces one probability-weighted
value distribution per underlying, and `bargain_hunter/valuation` prices every
candidate structure against it: stock, calls/LEAPS, cash-secured puts, covered
calls, verticals, collars, risk reversals, straddles and iron flies. It reports
expected return, P(loss), CVaR and capital at risk. Code does the maths and the LLM
writes the narrative.

## One-time setup
1. **Secrets** (repo → Settings → Secrets and variables → Actions):
   | secret | value |
   |---|---|
   | `SEC_USER_AGENT` | `Your Name your@email.com` (SEC requires it) |
   | `TELEGRAM_BOT_TOKEN` | from @BotFather |
   | `TELEGRAM_CHAT_ID` | your chat id (`getUpdates` after messaging the bot) |
   | `MASSIVE_API_KEY` | optional, free key from massive.com (more reliable daily prices than yfinance) |
2. **Actions tab → data-smoke-test → Run workflow.** Every data source is probed and the
   result lands in `ledger/smoke.json`.
3. **Actions → nightly-screens → Run workflow.** The first run seeds 5 years of prices
   (≈ 30–60 min). Later runs take ≈ 20–30 min.
4. The Claude scheduled task (created from the chat that built this) runs every
   weekday morning and follows `research/PROTOCOL.md`.

## Day to day
- **Tune** thresholds in `config.yaml` and commit.
- **Research any ticker on demand:** Actions → adhoc-pack → enter tickers. The next
  research run picks it up.
- **Price your own view:** write a `dist.json` and run
  `python -m bargain_hunter value --dist dist.json --chain chain.csv`.
- **See what growth is priced in:** `python -m bargain_hunter rdcf --price 85 --shares 2.4e9 --fcf 3e9`.
- **Read the record:**
  - `ledger/alerts.csv`: everything alerted
  - `ledger/performance.csv`: returns vs SPY
  - `research/memos/`: all memos

## Local development
```bash
python3.12 -m venv .venv && . .venv/bin/activate && pip install -r requirements.txt
python -m pytest -q                        # offline: synthetic market, no network needed
python -m bargain_hunter run --only value  # needs network to SEC / Yahoo / Cboe
```

## Data sources (all free)
- SEC EDGAR: XBRL frames for whole-market fundamentals, submissions, full-text search, filings
- Massive grouped daily bars (one call = whole market), with yfinance as the fallback
- Cboe delayed option chains, with yfinance as the fallback
- CFTC Commitments of Traders
- Yahoo futures contract months
- Kalshi public market data
- CEFConnect (best effort)
- your `insider-monitor` site, used as an insider-buying overlay
- live checks in research via your IBKR and insider-trades connectors

These are unofficial or delayed feeds for personal research. Treat every number as a
lead to verify. Nothing here is investment advice, and nothing places orders.
