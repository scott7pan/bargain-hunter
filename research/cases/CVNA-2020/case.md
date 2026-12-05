# Carvana Co. (CVNA): 2020-03-02 to 2021-08-31

**One line:** from a $29.35 close (20 Mar 2020) to $370.10 (10 Aug 2021), 12.6x; the controlling family and an existing holder recapitalised the company at $45 in a $600M direct offering at the bottom, and pandemic e-commerce demand plus a record used-car price spike turned a cash-burning retailer EBITDA-positive within six months.

## What happened

Carvana entered March 2020 as a fast-growing, loss-making online used-car retailer (FY2019 revenue $3.94B, +101%; net loss $364.6M; 10-K). On 30 Mar 2020 it withdrew guidance, paused launches, cut discretionary spending, extended its Ally receivables purchase agreement to $2.0B, and priced a registered direct offering of 13.33M Class A shares at $45.00 ($600M gross, no underwriter), with Ernest Garcia III and Ernest Garcia II each investing $25M (8-K and press release 30 Mar 2020). Demand fell in mid-March, weekly units were down ~30% y/y in early April and recovered to +20–30% y/y by early May (Q1 2020 letter, 6 May). A second offering of 5M shares followed on 18 May (underwriters paying $92.00; $460M). Results then stepped up: Q2 2020 units +25%, EBITDA margin −6.2%; Q3 2020 (29 Oct) units +39%, gross profit per unit $4,056, "our first EBITDA positive quarter" (1.4%); Q2 2021 (5 Aug 2021) units +96%, revenue $3.34B (+198%), GPU $5,120 and "our first ever quarter of positive net income" ($45M). FY2020 revenue $5.59B (+42%), FY2021 $12.81B (+129%). The Manheim index rose 14.2% (Dec 2020 y/y) and 46.6% (Dec 2021 y/y, adjusted), which is what lifted GPU.

**Corrections to the background notes:** the Manheim figures are December-over-December, not full-year; "gross margin 13% → 15%" is 12.9% (2019) → 14.2% (2020) → 15.1% (2021) by my arithmetic from reported gross profit; the first EBITDA-positive quarter was Q3 2020, not Q2; the "April 2020 strong March unit sales" story is not supported: the Q1 letter says demand slowed from mid-March and April started −30% y/y; the background omits the single most legible event, the $600M insider-led recapitalisation at $45 on 30 Mar 2020. The Fortune 500 entry (No. 483, June 2021) is confirmed.

## What was knowable, and when

| Date | Price | What became public | Where (filing / source) |
|---|---|---|---|
| 2020-02-26 | (Mar 2 close $82.36) | FY2019: revenue +101%, net loss $364.6M, guidance for 2020 | 10-K; Q4 2019 release |
| 2020-03-20 | $29.35 | Window low (−73% from $110 on 21 Feb, per background; not checked) | replay |
| 2020-03-30 | between $29.35 (20 Mar) and $45.91 (3 Apr); daily close not in replay | Guidance withdrawn; cost cuts; Ally facility to $2.0B; $600M direct offering at $45 with $25M each from Garcia II and Garcia III | 8-K cvna-20200330; press release; 424B2 |
| 2020-04-03 | $45.91 | Form 4 / 13D/A: Verde (Garcia II) 555,556 shares and CVAN Holdings (Mark Walter) 400,000 shares at $45, both bought directly from the issuer | SC 13D/A No. 11; CVAN Form 4 |
| 2020-05-06 | $91.15 | Q1: units +43%, revenue +45%; April −30% y/y then +20–30%; liquidity > $1B; "multiple years of runway" | Q1 2020 letter; 10-Q |
| 2020-05-18 | — | 5M-share follow-on, $92 to the company | 424B2; 8-K Ex. 99.1 |
| 2020-08-05 | Aug 3 close $159.49 | Q2: units +25%, EBITDA margin −6.2%, "strongest demand we have ever seen" | Q2 2020 letter |
| 2020-09-22 | Sep 1 close $227.19 | Pre-announces record Q3, about EBITDA breakeven | 8-K Ex. 99.1 |
| 2020-10-29 | Nov 2 close $185.01 | Q3: first EBITDA-positive quarter; GPU $4,056 | Q3 2020 letter |
| 2021-08-05 | Aug 2 close $333.95; peak $370.10 on 10 Aug | Q2 2021: first positive net income ($45M), units +96% | Q2 2021 letter |

The 30 Mar 2020 8-K was the moment a filings reader could act: the controlling shareholders put new money in at $45 when the stock had been under $30 ten days before, and the company said it had funding for "multiple years" (stated on 6 May). Whether online car buying would hold up under lockdown was not in any filing until the May letter.

## What our scan did (from replay.md)

- **Live signals:** only `events:litigation` on 2020-10-05 at $225.01 ("final judgment" in the notes indentures): noise. Nothing else could fire because CVNA was **never in the universe**: market cap is n/a for the whole window. Carvana is an Up-C with Class A (64.1M at 1 May 2020) and Class B (101.2M) shares on the cover; the cap calculation does not handle the two classes (review I3), and the dei fallback (F7) did not rescue it. Even Class A alone was ~$2.9B at $45, far above the $100M floor, so this is purely a data bug. Dollar volume ($170–490M a day) was never a problem.
- **Proposed rules:**
  - `insider_buying` 2020-04-03 at $45.91: +337% at 6m, +444% at 12m. But both "purchases" were allocations in the company's registered direct offering, not open-market buys (the CVAN Form 4 says "directly from the issuer"; the 13D/A footnote says the same for Verde). And CVAN Holdings is Mark Walter's vehicle, not a Garcia entity. The rule as specified (open-market buys) should not have fired; it fired because Form 4 code P covers both.
  - `simplification_event` from 2020-05-06 at $91.15: "receivership" and "discontinued operations" in credit-facility and indenture exhibits. Noise.
  - `earnings_reversal` and `quarterly_inflection`: never fired (never ≥ 50% below the 5-year high at an earnings date; no profitable quarter until Q2 2021, and then a tiny E/P).
  - `info:13D_filed`: 15 days, mostly Garcia 13D/A amendments for sales and pledges later in the window.
- **Universe:** never (data bug above).

## Lookalikes

None computed (no cross-sectional rule fired). The relevant comparison set would be every March–April 2020 issuer that sold equity to its insiders or controlling holders at a discount in a crash; I do not have that list. Survivorship: CVNA is a remembered winner; the many 2020 rescue raises that went nowhere are not in the sample.

## What would have caught it earlier

Screen-visible:
1. **Insider participation in a primary offering during a drawdown.** Form 4 code P rows whose footnote or the insider-trades connector's `offeringKind` marks them as bought from the issuer, by a 10% owner or officer, ≥ $10M or ≥ 1% of market cap, while ≥ 50% below the 1-year high. Fires 3 Apr 2020 at $45.91 (Form 4 date) or 30 Mar 2020 from the 8-K/press release. This is a different signal from open-market buying (it is a rescue, and often dilutive), so it belongs in F4 as a flagged sub-type, not merged into it.
2. **Fixing the Up-C market cap** (sum all share classes on the cover, or use `EntityPublicFloat`, or Class A plus exchangeable units) would have put CVNA in the universe throughout. That is a bug fix, logged against F7.

Research-only: that lockdown accelerated online car buying and that used-car prices would spike; neither was in filings in April 2020.

## Rules to log in FIXES.md

- **F4** (supporting fire, but on the wrong data): 2020-04-03 at $45.91, +444% at 12m, on issuer-direct offering allocations ($25.0M Verde, $18.0M CVAN). Amend the rule to exclude issuer allocations from "open-market" and log them as a separate flag (`insider_offering`). As a recapitalisation signal the case supports the flag; as evidence for open-market buying it supports nothing.
- **F7** (counter: still broken for Up-C): CVNA had n/a market cap through Aug 2021 despite a cover-page share count for each class.
- **F3** (noise): indenture/credit-agreement exhibits again.
- No new F-number: the offering sub-type is proposed inside F4.

## Verdict

Mostly a miss for a reason we can fix, not a missing rule: CVNA was invisible to every live screen because of the Up-C market-cap bug, and the one proposed rule that fired did so on mislabelled data. The case does suggest one general, testable signal, controlling holders buying primary stock in a crash, which the Form 4 data can separate from market buys. The bulk of the 12.6x came from an exogenous demand and price shock that no filing could have predicted in March 2020.
