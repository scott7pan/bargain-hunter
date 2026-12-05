# FedNat Holding Company (FNHC, later FNHCQ): 2022-01-03 to 2022-12-30

**One line:** the control for ACIC: same state, same hurricane-driven reinsurance crisis, same "insurance subsidiary into receivership", but the stock went from $1.52 (4 Jan 2022) to about $0.01 (Dec 2022) because nothing profitable was left above the failed insurer and the holding company carried ~$119M of debt that defaulted when the subsidiary did.

## What happened

FedNat was a Florida-centred homeowners insurer. FY2021: net loss $103.1M, combined ratio 184.6%, book value $3.40/share, long-term debt $118.8M at the holding company (Q4 2021 release, 3 Mar 2022). The plan was to exit non-Florida markets and run off Maison. In April 2022 Demotech downgraded FedNat Insurance Company (FNIC), which management said would impair its 1 Jul reinsurance placement and put it out of compliance with Florida OIR rules (Q1 2022 release, 9 May 2022: net loss $31.3M, book value $0.81). On 24 May 2022 it announced that Hale Partnership funds would put $15M into its Monarch National subsidiary for 60%, with FedNat investing $10M for 40%; Monarch took ~78–83k FNIC Florida policies from 1 Jun and FNIC's other Florida policies were cancelled 29 Jun (8-Ks 24 May and 6 Jul 2022). On 22 Sep 2022 Florida DFS petitioned for a receiver for FNIC because it could not "accomplish a solvent runoff"; the receivership would become an event of default on the $100M senior notes due 2029 and $21M convertibles due 2026 if not discharged in 60 days (8-K 23 Sep 2022). On 11 Dec 2022 FNHC and its MGA and service subsidiaries filed Chapter 11 in the Southern District of Florida with ~$6.5M of cash (8-K 12 Dec 2022). I did not verify the final equity recovery; the price (~$0.01) implies none was expected.

## What was knowable, and when

| Date | Price | What became public | Where (filing / source) |
|---|---|---|---|
| 2022-03-03 | $1.06 | FY2021 loss $103.1M, combined ratio 184.6%, BV $3.40, debt $118.8M; exit of non-Florida markets; no profitable segment disclosed | 8-K fnhcq4-2021pressrelease |
| 2022-04-21 | Apr close $1.33 | "Strategic alternatives" | 8-K fnhc-20220421 |
| 2022-05-09 | May close $0.43 | Q1 loss $31.3M; BV $0.81; Demotech downgrade of FNIC; non-compliance with OIR expected | 8-K fnhcq1-2022pressrelease |
| 2022-05-24 | $0.35 | Hale buys 60% of Monarch for $15M; FNIC Florida book moves to Monarch; FNIC's remaining Florida policies cancelled | 8-K pr52422 |
| 2022-07-06 | Jul close $0.36 | Monarch deal closed; noteholders waive default over the rating withdrawal temporarily; debt restructuring talks to follow | 8-K fnhc-20220630 |
| 2022-09-23 | Sep close $0.30 | DFS petitions for FNIC receiver; event of default on $121M of notes in 60 days | 8-K fnhc-20220922 (Item 2.04) |
| 2022-12-12 | ~$0.01 (Dec) | Chapter 11 for the holding company and its MGA | 8-K fnhc-20221211 (Item 1.03) |

A careful reader knew on 3 Mar 2022 that there was no profitable unit to keep, and on 23 Sep 2022 (Item 2.04) that the subsidiary's receivership would accelerate the parent's debt.

## What our scan did (from replay.md)

- **Live signals:** `events:litigation` on 2022-05-24 at $0.35 (phrase "final judgment" inside the Monarch stock subscription agreement): noise. No value, growth or forced-selling screen fired. FNHC was never in the universe (market cap $26M in Jan 2022, $5–8M from May; 20-day dollar volume under $200k except in Nov 2022).
- **Proposed rules:**
  - `simplification_event` first on 2022-03-03 at $1.06, then on 10 days through the Chapter 11 8-K; −75% at 6m, −100% at 12m. The same phrases ("placed into receivership", "run-off", "strategic alternatives", "discontinued operations") fired here and at ACIC.
  - `insider_buying`, `earnings_reversal`, `quarterly_inflection` never fired (no open-market Form 4 buys in the replay; no profitable quarter).
  - `info:13D_filed` 2022-04-06 and 2022-05-25 (Hale Partnership amendments; HPCM affiliates held 11.27% per the 6 Jul 8-K).
- **Universe:** never.

## Lookalikes

No lookalike table (no rule with a cross-section fired). FNHC is itself the lookalike for ACIC's `simplification_event` fires: both had receivership/run-off language within months of each other, one went up ~46x from its low and the other to zero. Survivorship: FNHC only appears because the inbox named its CIK; the replay engine's lookalike tables would never have priced it (no current ticker).

## What would have caught it earlier

This case is about what should have stopped a buy, not caught one.
1. **Holding-company debt that cross-defaults on a subsidiary receivership.** The 23 Sep 2022 8-K Item 2.04 states it outright; the debt itself ($118.8M, about 4–5x the Jan 2022 market cap) was on the balance sheet from the start. Screen-visible: `LongTermDebt` (parent-only schedule or consolidated) vs market cap, and 8-K Item 2.04.
2. **No surviving segment with positive pre-tax income.** The Q4 2021 release gave Florida premiums but no profitable segment; the 184.6% combined ratio was the whole company. ACIC, by contrast, reported its commercial segment at $35.8M pre-tax.
3. **The good unit was sold down, not kept.** FedNat kept 40% of Monarch for $10M; ACIC kept 100% of American Coastal.

Research-only: the Demotech downgrade and reinsurance placement risk were in the releases but need reading, not a screen.

## Rules to log in FIXES.md

- **F3** (counter-case): fired 2022-03-03 at $1.06; −100% at 12m. Same phrases as ACIC. Confirms F3 cannot stand alone.
- **F11** (consistent, would not have fired): no reportable segment with positive trailing pre-tax income. Add a guard: do not fire if holding-company debt exceeds the surviving segments' annual pre-tax income × 3, or an 8-K Item 2.04 has been filed. FNHC would have failed both guards (debt $118.8M vs no positive segment income; Item 2.04 on 23 Sep 2022). I log FNHC under F11 as a control the rule correctly excludes, not as support.
- No new rule.

## Verdict

FNHC shows the "subsidiary into receivership" story is not a signal by itself: it is the trigger at both a 46x winner and a zero. What separated them was screenable from the filings: a profitable surviving segment (ACIC: commercial $35.8M pre-tax; FNHC: none) and parent-level debt that defaults with the subsidiary (FNHC: $121M of notes with an Item 2.04 default trigger). That argues for F11 with a debt guard and against any use of F3's phrases on their own.
