# Ultralife (ULBI) — EnerSys $16 cash tender — PASS (conviction 2, screen artifact)

**One-liner:** A clean strategic tender priced about right. At $15.69 the market already implies about 97% completion. The pack's "64%/yr, 23% implied completion, -1% downside" came from a stale expiry date and a post-announcement "unaffected" price.

## What the market is missing
Nothing we can identify. EnerSys (NYSE: ENS) offers $16.00 cash through EnerSys Mergersub. The offer expired on 3 Dec and was **extended to 5:00 pm NYC, 30 Dec 2026** because the HSR waiting period and UK National Security and Investment Act (NSIA) clearance were still outstanding (EnerSys release, SC TO-T/A Amendment 2, 4 Dec 2026, [Ex. (a)(1)(G)](https://www.sec.gov/Archives/edgar/data/0000875657/000119312526487689/d174304dex99a1g.htm)).
- Tendered: about 13,812,691 shares, about 65.4% of outstanding as of 3 Dec. The minimum condition is more than 50%, so it is already met. Whitmore holders (about 40.3%) signed a support agreement.
- There is no financing condition: the roughly $320M comes from cash on hand and existing credit facilities. A DGCL 251(h) back-end merger pays the same $16.
- Outside date is 27 Apr 2027, extendable 2x60 days for antitrust only ([Offer to Purchase](https://www.sec.gov/Archives/edgar/data/0000875657/000119312526435071/d153599dex99a1a.htm)).
- Termination fee and reverse termination fee are both reportedly $10.3M. This came from a model summary of the unread part of the Offer to Purchase and is **unverified**.

**Screen artifact:** the pack used the 3 Dec expiry (14 days, already past) and an "unaffected" price of $15.61 (the 28 Oct close, *after* the announcement). The real unaffected close was **$6.01 on 26 Oct 2026** (pack prices.csv). Break downside is therefore about -60%, not -1%. Implied completion is (15.69-6.5)/(16-6.5), about 97%, not 23%.

## Fair value
| Scenario | Prob | Value | Rationale |
|---|---|---|---|
| Completes after HSR + NSIA | 0.96 | $16.00 | Strategic buyer, no financing condition, minimum met; base rate: all 60 deals with 0-5% spreads in the 2025-26 study closed |
| Breaks (block, MAE) | 0.04 | $6.50 | Pre-deal $6.01. NSIA/HSR on batteries/defence power is a small but real risk |

The engine gives EV $15.62 vs spot $15.69, upside -0.4%, P(loss) 0.29 (dispersion floor), asymmetry 0.81.

## Best instrument
Long stock, if anything. E[return] -1.1% over 2 months (engine). The options chain has one contract and is unusable. The spread is $0.31 (2.0%). If paid around early January that is about 12-24%/yr, but annualised it shrinks fast with any further extension. It looks like a T-bill-plus trade with a -60% tail, not a bargain.

## Catalysts, risks, kill
- **Catalysts:** HSR expiry or early termination, NSIA clearance, offer expiry 30 Dec.
- **Risks:** an HSR second request (it would push timing into 2027), NSIA conditions, MAE.
- **Kill:** a second request or NSIA call-in notice.

## Data checked
- **Live:** IBKR last $15.69 (prior close $15.70; pre-open, frozen).
- **Insider-trades:** no open-market buys or sells since Jun 2026.
- **Web:** EnerSys release and Schedule TO/A (4 Dec), Offer to Purchase (28 Oct), read through a web-fetch agent.
- **Not verified:** termination fee amounts. Crowding: low (no write-ups found beyond news).
