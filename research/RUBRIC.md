# Research rubric

## 1. Thesis test (every idea)
1. What does the market believe, as shown by the price? Reverse it: what growth,
   margin or deal probability is implied by today's price?
2. Why is that belief wrong, and which **checkable facts** show it?
3. What makes the market change its mind, and **when** (catalyst + timeline)?
4. If I am wrong, what is the loss and how would I know early (kill criteria)?

## 2. Value-trap checklist
- Secular decline (shrinking market, technology substitution) vs a cyclical/temporary hit
- Capital allocation: empire building, serial dilution (S-1/S-3/424B filings, ATM programs)
- Debt: maturities within 24 months, covenants, floating-rate exposure, refinancing rate
- Accounting quality: FCF far below net income, capitalised costs, rising receivables/inventory
  vs sales, auditor change, late filings, restatements, going-concern language
- Customer or supplier concentration; related-party transactions
- Controlling shareholder with misaligned incentives; dual-class governance
- "Cheap" only because of a one-off gain inside the latest fiscal year

## 3. Turnaround / multi-bagger patterns (from Keji's scout case studies)
Observed across past multi-baggers (SNDK, CVNA, ANF, BTU, DAC, ACIC, APP, CELH and others):
- Hated or orphaned sector with **improving** fundamentals (nearly universal)
- A preceding "destruction year" earnings hit; then **margin expansion** as the main driver
- Sequential acceleration in an operating metric; first strong positive post-earnings
  reaction after a run of misses; estimate revisions cascading upward
- Balance-sheet repair: out-of-court restructuring taking bankruptcy off the table, asset
  sales to deleverage, aggressive buybacks at depressed prices
- Founder-CEO with a large stake; open-market insider buying in distress
- Accelerants: spin-off, index inclusion, short-seller attacks that prove wrong

**Sustained vs peak-and-fade:** sustained runs had *concurrent earnings beats and a durable
moat*; peak-and-fade runs (e.g. LUMN, UUUU) had a narrative or catalyst without earnings
follow-through. Treat a catalyst without earnings support as a trade, not an investment.

## 4. Growth at a fair price (the "futuristic eye")
The question is not "is it cheap on today's numbers?" but "is it cheap on what it will
earn in 2-3 years, and how sure can we be?" A business can look expensive on trailing
P/E and still be a bargain if earnings are about to multiply, as many AI value-chain
suppliers did from late 2022.
- **Expectations first:** run a reverse DCF (`python -m bargain_hunter rdcf`). What growth
  is priced in? Your edge is the gap between that and a growth path you can defend.
- **Variant perception must be specific:** capacity coming online, signed contracts and
  backlog (RPO), pricing, new products, customers' capex guidance. "AI is big" is not one.
- **Signals consensus is behind:** estimates rising faster than the price, backlog growing
  faster than revenue, lengthening lead times, repeated beat-and-raise, accelerating
  revenue with stable or rising gross margin.
- **Position in the value chain:** chokepoints (scarce capacity, long qualification
  cycles, IP, switching costs) keep pricing power; interchangeable suppliers do not.
  Second- and third-order suppliers are often where the market is slowest.
- **Peak-cycle trap:** cyclicals (memory, semicap, commodity hardware, shipping) show
  their lowest P/E at the top. Compare margins with a full cycle, check inventories and
  where customers are in their capex cycle; the bear case uses normalised earnings.
- **Quality of earnings:** stock-based compensation and dilution, cash conversion,
  customer concentration (e.g. a few hyperscalers).
- **Valuation:** horizon 24-36 months; value per scenario = earnings power at the horizon
  x an exit multiple that fits the growth *then* (multiples usually compress as growth
  slows) + net cash. Bear = estimate cuts plus de-rating; bull = beats plus a
  sustained multiple.
- **Exit discipline:** the thesis breaks if revisions turn down, backlog shrinks, gross
  margin falls, or key customers cut capex. Write these as kill criteria.

## 5. Hard-fair-value situations
- **Tender offers**: price, conditions, proration, odd-lot priority (holders of < 100 shares are
  usually exempt from proration), expiry, financing. Return = (price − cost)/cost over days to
  payment.
- **Mergers**: consideration, financing, approvals (HSR, CFIUS, EU/UK/China), shareholder
  vote, termination fees, outside date, standalone downside if broken. Signed, financed,
  friendly deals without antitrust overlap complete in most cases; lower the probability for
  regulatory, financing or vote risk.
- **Liquidations**: distributions announced vs cash/securities on hand, wind-down costs,
  contingent liabilities, timing. Discount slow cases at ≥ 10%.
- **SPAC below trust**: trust per share incl. accrued interest, redemption deadline,
  extension votes; any rights/warrants are free optionality.
- **Fund discounts (CEF/BDC)**: NAV quality and trend, distribution coverage, leverage,
  activist holders, tender offers or conversion votes that would close the discount.

## 6. Choosing the instrument
- Strong conviction on direction **and** cheap IV → long calls / LEAPS / call spreads
  (check the valuation output's P(loss)).
- Want to own it lower and IV is rich → cash-secured puts.
- Already own it / fair value capped near-term → covered calls or collars.
- Hard-FV with a known payoff → usually the stock itself (options rarely add value).
- Growth with a 2-3 year thesis → compare stock, LEAPS and call spreads in the valuation
  output; IV on growth names is often high, which can make the stock or a spread better
  than outright calls. Cash-secured puts to enter on pullbacks.
- Vol ideas → defined-risk structures (straddles / iron flies), sized small.
- Undefined-risk positions (naked shorts, futures) need an explicit stop and size ≤ 2% of capital
  at risk; say so in the sizing note.

## 7. Calibration
- Probabilities are beliefs: write the reason for each scenario's probability.
- If the expected value depends on one heroic assumption, conviction ≤ 2.
- Prefer being roughly right on the downside over precise on the upside.
