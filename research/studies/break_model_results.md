# Merger break-risk model: FAILED the pre-registered test (2026-12-06)

**Verdict: no edge found; the model is not built into the live deal book.**

- On the 2022-2025 test deals, adding the filing features made predictions worse, not better:
  log-loss 0.120 vs 0.107 for the spread-and-implied-probability baseline (-12.6%; the bar was
  +5%), and the ability to rank breaks fell from AUC 0.69 to 0.53 (0.5 is a coin flip).
- The trading rule never fired: the model never beat the market's probability by 10 points.
- Why: breaks are rare and hard to label from filings. Of 1,502 cash deals collected, 845 had a
  usable proxy price and resolved; only 16 of those broke (12 in training, 4 in the test years).
  With 12 breaks, two dozen features fit noise. The test was underpowered, but the criteria were
  fixed in advance and the result stands: there is no evidence here that filing facts beat the spread.
- Criterion 3 (hand-checked labels) is moot. A spot check found the labels imperfect in both
  directions: TeamHealth (closed Feb 2017) was mislabelled broken because its closing-day 8-K
  ended a credit agreement (rule fixed), while Sparton's broken label was right (Ultra
  Electronics deal blocked on antitrust grounds, March 2018). Some real breaks were missed
  (Albertsons/Kroger, TaskUs, PNM) because they were not filed as Item 1.02 terminations, and
  seven 'breaks' were the acquirer's side of a deal.

**What this means for the system.** Merger research keeps the spread and the 2025 study's base
rates as its yardstick. Merger arbitrage stays a place to park cash in 2-5% spreads with a
clear timeline, and a place where research might occasionally judge a specific risk better than
the market (as with Intermex), not a modelled edge.

## Exploratory (not part of the test): break rates by feature, 2012-2025 cash deals

resolved cash deals 1421, breaks 27 (1.9%), topped 10. Excluded by hand: the acquirer-side records (Energy Transfer x2, Walgreens, HealthEquity,
Owens & Minor, Steel Partners, Ellington); TeamHealth counted as closed. Break recall is incomplete,
so the true rates are higher; most rows rest on 1-4 breaks and are hints, not odds.

| feature | deals with it | breaks | break rate | rate without |
|---|---|---|---|---|
| China's SAMR review | 17 | 2 | 11.8% | 1.8% |
| majority-of-minority vote | 52 | 3 | 5.8% | 1.8% |
| CFIUS review | 104 | 4 | 3.8% | 1.7% |
| energy/utility regulators | 22 | 1 | 4.5% | 1.9% |
| foreign buyer | 22 | 1 | 4.5% | 1.9% |
| go-shop | 163 | 5 | 3.1% | 1.7% |
| EU review | 28 | 1 | 3.6% | 1.9% |
| bank regulators | 32 | 1 | 3.1% | 1.9% |
| reverse termination fee | 421 | 8 | 1.9% | 1.9% |
| CVR | 123 | 2 | 1.6% | 1.9% |
| no financing condition | 592 | 9 | 1.5% | 2.2% |
| tender offer | 442 | 6 | 1.4% | 2.1% |
| private-equity buyer | 411 | 2 | 0.5% | 2.5% |
| 2+ regulators besides HSR | 54 | 3 | 5.6% | 1.8% |
| stated value >= $1bn | 342 | 4 | 1.2% | 2.1% |
| premium > 50% | 278 | 4 | 1.4% | 2.0% |
| spread > 5% at proxy (priced deals) | 105 | 4 | 3.8% | 1.7% |

---

## Raw output of the pre-registered run

Run 2026-12-06. Criteria: `break_model_PREREG.md`.

- Deals used: 665 train (2012-2021, 12 breaks), 180 test (2022-2025, 4 breaks).
- Baseline (spread + implied probability): log-loss 0.1068, Brier 0.0218, AUC 0.688.
- Model (baseline + filing features): log-loss 0.1203, Brier 0.0225, AUC 0.530.
- Log-loss improvement: -12.6% (needs 5%).
- Rule (model beats baseline by 10+ points): 0 deals, 0 breaks (needs 30+ deals and T-bills + 3pp).
- Criteria: {'1_log_loss_5pct': False, '2_rule_30_deals_tbill_plus_3': False, '3_labels_hand_checked': None}.
- **Keep the model: False** (pending the hand check of labels).

## Largest coefficients (standardised)

- debt_commitment: -0.75
- days_to_outside: +0.65
- reg_china: -0.64
- support_pct: +0.63
- target_fee_pct_missing: -0.63
- go_shop: -0.63
- private_equity: +0.54
- log_value_missing: -0.53
- has_reverse_fee: -0.43
- reg_cfius: -0.28
- cvr: +0.26
- tender_offer: -0.25

## Hand-check sample (30 random resolved deals)

| name | announced | label | outcome date |
|---|---|---|---|
| IGM Biosciences, Inc. | 2025-07-01 | closed | 2025-08-14 |
| ALLEGHANY CORP /DE | 2022-03-21 | closed | 2022-10-19 |
| Conmed Healthcare Management, Inc. | 2012-07-18 | closed | 2012-08-29 |
| MModal Inc. | 2012-07-03 | closed | 2012-08-17 |
| Multi Packaging Solutions International Ltd | 2017-01-24 | closed | 2017-06-06 |
| ICC Holdings, Inc. | 2024-06-10 | closed | 2025-03-13 |
| EMPIRE DISTRICT ELECTRIC CO | 2016-02-09 | closed | 2017-01-03 |
| SOLTA MEDICAL INC | 2013-12-17 | closed | 2014-01-23 |
| ORBITAL ATK, INC. | 2017-09-18 | closed | 2018-06-07 |
| KEYNOTE SYSTEMS INC | 2013-06-24 | closed | 2013-08-22 |
| FITBIT, INC. | 2019-11-01 | closed | 2021-01-14 |
| Chemtura CORP | 2016-09-26 | closed | 2017-04-21 |
| Voltari Corp | 2019-03-25 | closed | 2019-09-25 |
| Dayforce, Inc. | 2025-08-21 | closed | 2026-02-04 |
| MIPS TECHNOLOGIES INC | 2012-11-08 | closed | 2013-02-07 |
| ENVESTNET, INC. | 2024-07-11 | closed | 2024-11-25 |
| PEP BOYS MANNY MOE & JACK | 2015-10-26 | closed | 2016-02-04 |
| Catalent, Inc. | 2024-02-05 | closed | 2024-12-18 |
| FOOT LOCKER, INC. | 2025-05-15 | closed | 2025-09-08 |
| Bioverativ Inc. | 2018-01-22 | closed | 2018-03-08 |
| ASPEN INSURANCE HOLDINGS LTD | 2018-08-28 | closed | 2019-02-15 |
| Forma Therapeutics Holdings, Inc. | 2022-09-01 | closed | 2022-10-14 |
| ZOGENIX, INC. | 2022-01-19 | closed | 2022-03-07 |
| GENERAL CABLE CORP /DE/ | 2017-12-04 | closed | 2018-06-06 |
| 1st Century Bancshares, Inc. | 2016-03-11 | closed | 2016-07-01 |
| DENNY'S Corp | 2025-11-04 | closed | 2026-01-16 |
| Mellanox Technologies, Ltd. | 2019-03-11 | closed | 2020-04-27 |
| Gannett Co., Inc. | 2016-06-27 | closed | 2019-11-20 |
| HUMAN GENOME SCIENCES INC | 2012-07-16 | closed | 2012-08-01 |
| SOTHEBYS | 2019-06-17 | closed | 2019-10-03 |
