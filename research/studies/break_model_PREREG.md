# Merger break-risk model: pre-registered test (written 2026-12-05, before any data)

**Question.** Do facts in a deal's own filings predict whether it closes better than the
market's spread already does? If not, merger arbitrage gives this system no edge beyond the
2-5% "cash parking" deals, and the model is not built into the live deal book.

**Data.** US-listed targets that announced an Agreement and Plan of Merger in an 8-K,
2012-2025, from EDGAR only:
- terms and risk features from the announcement 8-K and press release;
- outcome from the target's later filings (completion 8-K Item 2.01, Form 25, Form 15 =
  closed; 8-K Item 1.02 termination of the merger agreement = broken; a termination for a
  superior proposal = topped);
- prices from the merger proxy or tender documents (last close before announcement, close
  on the latest practicable date), with Yahoo for targets still trading.

**Split.** Fit on deals announced 2012-2021; test once on 2022-2025. No tuning on the test set.

**Baseline.** Logistic regression of completion on the market-implied completion
probability at the proxy date (and the gross spread).

**Model.** The baseline plus the filing features (fees, regulators, financing, go-shop,
voting support, buyer type, size, premium, consideration, days to outside date).

**Keep the model only if all of these hold on the 2022-2025 test set:**
1. Log-loss at least 5% lower than the baseline.
2. With at least 30 test deals in the rule, buying cash deals where the model's completion
   probability exceeds the market-implied one by 10 points or more returns at least
   T-bills + 3 percentage points a year, breaks included.
3. Outcome labels check out on a random hand-checked sample of 30 deals (at least 27 right).

**Otherwise:** the result is published in this folder, the model is not wired into the
live system, and merger research keeps using the spread and the study's base rates.
