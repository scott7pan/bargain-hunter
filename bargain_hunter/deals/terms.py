"""Deal terms from filing text: who is being bought, for what, by when, and whether the deal is
still live. Rules are regex-based and conservative: when a term cannot be read with confidence it
stays None and the research step reads the filing instead.

Inputs are plain text (html already stripped) of the filing's main document and its press-release
or offer-document exhibits. Every function is pure so it can be tested on saved filings.
"""
from __future__ import annotations

import datetime as dt
import re
from collections import Counter
from dataclasses import asdict, dataclass, field

MONTHS = "January|February|March|April|May|June|July|August|September|October|November|December"
DATE_RE = rf"(?:{MONTHS})\s+\d{{1,2}},\s+20\d\d"
NUM = r"\d{1,4}(?:,\d{3})*(?:\.\d{1,4})?"


@dataclass
class Terms:
    kind: str                           # merger | tender | liquidation
    status: str = "announced"           # announced | amended | completed | terminated | spac | not_a_deal
    role: str = "unknown"               # target | acquirer | issuer | bidder | unknown
    cash: float | None = None           # cash per target share
    ratio: float | None = None          # acquirer shares per target share
    acquirer: str | None = None         # acquirer / bidder name as written
    target: str | None = None           # target name as written (when the filer is the acquirer or bidder)
    cvr: bool = False
    price_low: float | None = None      # Dutch tender range
    price_high: float | None = None
    odd_lot: bool = False
    tender_size_usd: float | None = None
    expires: str | None = None          # tender expiry (ISO date)
    expected_close: str | None = None   # end of the stated closing window (ISO date)
    close_text: str | None = None
    dist_low: float | None = None       # liquidation: estimated distributions per share
    dist_high: float | None = None
    trading_symbols: list[str] = field(default_factory=list)
    counter_tickers: list[str] = field(default_factory=list)   # other listed parties named in the filing
    notes: list[str] = field(default_factory=list)

    def to_dict(self) -> dict:
        return {k: v for k, v in asdict(self).items() if v not in (None, [], False)}

    @property
    def live(self) -> bool:
        return self.status in ("announced", "amended")


def _flat(text: str) -> str:
    return re.sub(r"\s+", " ", text.replace("“", '"').replace("”", '"').replace("’", "'")
                  .replace("\xa0", " "))


def _num(s: str) -> float:
    return float(s.replace(",", ""))


def _date(s: str) -> dt.date | None:
    try:
        return dt.datetime.strptime(re.sub(r"\s+", " ", s), "%B %d, %Y").date()
    except ValueError:
        return None


# --- cover page ----------------------------------------------------------------------------
def trading_symbols(text: str) -> list[str]:
    """Tickers from the 8-K / proxy cover page table (Title of class | Trading Symbol | Exchange)."""
    t = _flat(text[:20_000])
    i = t.lower().find("trading symbol")
    if i < 0:
        return []
    seg = t[i:i + 1200]
    seg = re.split(r"Indicate by check mark|Check the appropriate box", seg)[0]
    syms = re.findall(r"\b([A-Z]{1,5}(?:[.-][A-Z]{1,2})?)\s+(?:The\s+)?(?:Nasdaq|NASDAQ|New York Stock Exchange|NYSE|"
                      r"Cboe|CBOE|NYSE American|The New York Stock Exchange)", seg)
    bad = {"LLC", "INC", "THE", "NYSE", "ARCA", "USD", "N/A"}
    return list(dict.fromkeys(s for s in syms if s not in bad))


# --- shared price parsing ----------------------------------------------------------------------
PAR_RE = re.compile(r"par value|\$\s?" + NUM + r"\s+par\b|no par|stated value", re.I)


def _cash_prices(t: str) -> list[float]:
    """Per-share cash amounts offered to holders, ignoring par values and per-share financials."""
    pats = [
        r"right to receive,?\s+(?:without interest[^$]{0,80})?(?:cash in an amount equal to |an amount in cash equal to |a cash payment of |cash of )?\$\s?(" + NUM + r")",
        r"\$\s?(" + NUM + r")\s+per\s+(?:share|Share|common share|ordinary share)[,]?\s+(?:in cash|net to the seller in cash|payable in cash)",
        r"\$\s?(" + NUM + r")\s+in cash(?:,)?\s+(?:per|for each)\s+(?:share|Share|outstanding share)",
        r"(?:for|at|of)\s+\$\s?(" + NUM + r")\s+per\s+(?:share|Share)\s+in\s+(?:cash|an all-cash)",
        r"(?:purchase price|offer price|cash consideration|Merger Consideration|Offer Price)[^$.]{0,60}\$\s?(" + NUM + r")\s+per\s+(?:share|Share)",
        r"all-cash transaction (?:valued at|for|of)\s+\$\s?(" + NUM + r")\s+per\s+share",
    ]
    vals = []
    for p in pats:
        for m in re.finditer(p, t):
            ctx = t[max(0, m.start(1) - 22): m.end(1) + 12]   # just around the number itself
            if PAR_RE.search(ctx):
                continue
            v = _num(m.group(1))
            if 0.05 <= v <= 5000:
                vals.append(v)
    return vals


def _mode(vals: list[float]) -> float | None:
    return Counter(vals).most_common(1)[0][0] if vals else None


# --- status and role (mergers) ---------------------------------------------------------------
SPAC_NAME_RE = re.compile(r"Acquisition (?:Corp|Co\b|Company|Inc)|Capital Acquisition|SPAC|Merger Corp", re.I)
COMPLETED_RE = re.compile(
    r"Item 2\.01\.?\s+Completion of Acquisition|"
    r"(?:was|were) (?:automatically )?(?:cancell?ed and )?(?:automatically )?converted into the right to receive|"
    r"(?:completed|consummated|closed) (?:its |the )?(?:previously announced |previously disclosed )?(?:merger|acquisition|"
    r"Merger|Acquisition|transaction|Transactions?)\b|(?:Merger|merger|Transaction) (?:became|was) effective", re.I)
TERMINATED_RE = re.compile(r"terminated the (?:Merger Agreement|Agreement and Plan of Merger|merger agreement)|"
                           r"(?:entered into|executed) a (?:mutual )?termination agreement|"
                           r"(?:delivered|received) (?:a )?(?:written )?notice of termination of the (?:Merger Agreement|merger agreement)|"
                           r"Merger Agreement (?:was|has been) terminated", re.I)
AMEND_RE = re.compile(r"Amendment (?:No\. \d+ )?to (?:the )?(?:Agreement and Plan of Merger|Merger Agreement)|"
                      r"amend(?:s|ed) the (?:previously announced )?(?:Merger Agreement|Agreement and Plan of Merger)", re.I)
NEW_RE = re.compile(r"entered into an Agreement and Plan of Merger|entered into a (?:definitive )?(?:merger agreement|"
                    r"Merger Agreement)|definitive (?:merger )?agreement (?:under which|pursuant to which|to (?:be )?acquire)", re.I)
TICKER_MENTION_RE = re.compile(r"\((?:NASDAQ|Nasdaq|NYSE|NYSE American|NYSE Arca|Cboe|CBOE|OTCQX|OTCQB|OTC|TSX|LSE|ASX)"
                               r"(?:\s*/\s*\w+)?\s*:\s*\$?([A-Z][A-Z.\-]{0,6})\)")
AWARD_RE = re.compile(r"\b(?:RSU|option|Option|restricted stock unit|Restricted Stock|warrant|Warrant|award|Award|PSU|"
                      r"performance|Performance|Preferred|preferred|unit of|Unit of|membership interest)", re.I)


def _aliases(t: str, name: str) -> list[str]:
    """How the filing refers to the registrant: 'the Company' plus any defined short name."""
    out = ["the Company"]
    words = [w.strip(",.") for w in (name or "").split()]
    first = words[0] if words else ""
    if first and first.upper() not in ("THE", "FIRST", "AMERICAN", "NEW", "UNITED", "NATIONAL", "GLOBAL"):
        out.append(first if not first.isupper() or len(first) <= 4 else first.title())
    if first:
        m = re.search(re.escape(first) + r"[^()]{0,120}?\(\s*(?:the\s+)?\"\s*([A-Z][\w&.\- ]{1,40}?)\s*\"", t[:40_000], re.I)
        if m and m.group(1).strip() not in ("Company", "Parent", "Merger Sub", "Purchaser"):
            out.append(m.group(1).strip())
    return [a for a in dict.fromkeys(out) if a]


def _has_alias(seg: str, aliases: list[str]) -> bool:
    return any(re.search(r"\b" + re.escape(a) + r"\b", seg) for a in aliases) or \
        bool(re.search(r"\bCompany(?:'s)? (?:Common Stock|Shares|Share|common stock|Stock|Ordinary Shares)|"
                       r"\bof the Company\b", seg))


def merger_role(t: str, name: str) -> tuple[str, str | None]:
    """'target' when the registrant's shares are being converted, 'acquirer' when another company's
    are; returns the other company's name when the registrant is the acquirer."""
    al = _aliases(t, name)
    st = sa = 0
    other: Counter = Counter()
    for m in re.finditer(r"(?:will|shall|would) (?:automatically )?(?:be )?(?:cancell?ed and )?(?:automatically )?"
                         r"converted (?:automatically )?into the right to receive", t):
        w = t[max(0, m.start() - 450): m.start()]
        k = w.rfind("each ")
        seg = w[k:] if k >= 0 else w[-250:]
        if AWARD_RE.search(seg[:90]):
            continue
        if _has_alias(seg, al):
            st += 2
        else:
            n = re.search(r"\bof ([A-Z][\w&.\-']+(?: [A-Z][\w&.\-']+){0,3})", seg)
            if n and n.group(1) not in ("Parent", "Merger Sub", "Delaware"):
                sa += 2
                other[n.group(1)] += 1
    for m in re.finditer(r"merge (?:with and )?into ([A-Z\"][^,(.;]{0,60})", t):
        x = m.group(1).strip(' "')
        if _has_alias(x, al) or re.match(r"(?:the )?(?:Company|Merger Sub|Merger Subsidiary|Parent|Purchaser|Acquir|Buyer|"
                                         r"a (?:direct |indirect )?wholly|Holdco|HoldCo|Surviving|the Surviving)", x):
            st += 1
        else:
            sa += 1
            other[re.split(r"\s+(?:with|and)\s+", x)[0]] += 1
    al_re = "|".join(re.escape(a) for a in al)
    st += 2 * len(re.findall(rf"(?:{al_re})\W{{0,3}}(?:has agreed to be|to be|will be|agreed to be) acquired by", t))
    st += 2 * len(re.findall(rf"(?:to acquire|will acquire|acquisition of) (?:all (?:of )?the outstanding shares of )?(?:{al_re})\b", t))
    for m in re.finditer(rf"(?:{al_re})(?:\s*\([^)]*\))?\W{{0,3}} (?:to acquire|will acquire|has agreed to acquire|agreed to acquire|"
                         rf"announced (?:that it has entered into )?a definitive agreement to acquire)\s+([A-Z][\w&.\-']+(?: [A-Z][\w&.\-']+){{0,3}})", t):
        sa += 2
        other[m.group(1)] += 1
    if st > sa:
        return "target", None
    if sa > st:
        return "acquirer", other.most_common(1)[0][0] if other else None
    return "unknown", None


def mentioned_tickers(t: str) -> list[str]:
    return list(dict.fromkeys(TICKER_MENTION_RE.findall(t)))


def _counterparty(t: str) -> str | None:
    m = re.search(r"((?:[A-Z][\w.&'\-]*\s){0,5}[A-Z][\w.&'\-]*),?\s*(?:an? [^(\"]{0,90})?\(\s*\"\s*(?:Parent|Buyer|"
                  r"Acquiror|Acquirer|Purchaser)\s*\"", t)
    if not m:
        return None
    name = m.group(1).strip(" ,")
    return None if re.fullmatch(r"(?:Inc|LLC|Ltd|Corp|Corporation|L\.P|LP|plc)\.?", name) else name


def _ratio(t: str) -> float | None:
    m = re.search(r"(?:right to receive|exchange(?:d)? for|receive)\s[^.]{0,120}?(\d+\.\d{2,6})\s+(?:\(the \"[^\"]+\"\)\s+)?"
                  r"(?:of a\s+)?(?:fully paid and non-assessable\s+)?(?:share|shares)\s+of\s+(?:[A-Z][\w.&' ]{0,60}?\s)?"
                  r"(?:Class [A-C]\s)?(?:common|ordinary|Common|Ordinary)", t)
    if m:
        return float(m.group(1))
    m = re.search(r"exchange ratio of (\d+\.\d{2,6})", t, re.I)
    return float(m.group(1)) if m else None


QUARTER_END = {"first": (3, 31), "second": (6, 30), "third": (9, 30), "fourth": (12, 31)}
HALF_END = {"first": (6, 30), "second": (12, 31)}


def _close_window(t: str) -> tuple[str | None, str | None]:
    m = re.search(r"(?:expected|anticipated) to (?:close|be completed|be consummated|complete)[^.]{0,80}?"
                  r"(?:in|during|by|before|by the end of|in the)\s+(?:the\s+)?(?:calendar\s+)?"
                  r"(first|second|third|fourth|end of the first|end of the second|end of the third|end of the fourth|"
                  r"early|mid|late|middle of|first half of|second half of|end of)?[\s-]*"
                  r"(quarter|half)?\s*(?:of\s+)?(?:calendar\s+|fiscal\s+|fiscal year\s+)?(20\d\d)", t, re.I)
    if not m:
        return None, None
    word = (m.group(1) or "").lower().replace("end of the ", "").replace("end of", "").strip()
    unit = (m.group(2) or "").lower()
    y = int(m.group(3))
    if unit == "quarter" and word in QUARTER_END:
        mm, dd = QUARTER_END[word]
    elif (unit == "half" and word in HALF_END) or word in ("first half of", "second half of"):
        mm, dd = HALF_END[word.split()[0]]
    elif word == "early":
        mm, dd = 4, 30
    elif word in ("mid", "middle of"):
        mm, dd = 7, 31
    else:  # late, end of, or just the year
        mm, dd = 12, 31
    tail = t[m.end(): m.end() + 60]
    m2 = re.match(r"\s*or (?:the )?(?:early|first half of|in the first half of)?\s*(20\d\d)", tail)
    if m2:  # "end of 2027 or the first half of 2028": take the later window
        y2 = int(m2.group(1))
        return dt.date(y2, 6, 30).isoformat() if "half" in tail[:40] else dt.date(y2, 4, 30).isoformat(), (m.group(0) + tail[:m2.end()])[:200]
    return dt.date(y, mm, dd).isoformat(), m.group(0)[:160]


def parse_merger(texts: list[str], name: str = "", main_count: int = 2) -> Terms:
    """texts: main document first, then press releases, then the merger agreement. Role and status
    come from the main document and press releases only: inside a merger agreement 'the Company'
    always means the target."""
    main = _flat(texts[0]) if texts else ""
    ours = _flat(" \n ".join(texts[:main_count]))
    allt = _flat(" \n ".join(texts))
    tm = Terms(kind="merger", trading_symbols=trading_symbols(texts[0] if texts else ""))
    body = main[main.find("Item "):] if "Item " in main else main
    if SPAC_NAME_RE.search(name or "") or (re.search(r"Trust Account", body) and re.search(r"Business Combination", body)):
        tm.status = "spac"
    elif COMPLETED_RE.search(body[:25_000]):
        tm.status = "completed"
    elif TERMINATED_RE.search(body[:25_000]):
        tm.status = "terminated"
    elif AMEND_RE.search(body[:6000]):
        tm.status = "amended"
    elif not (NEW_RE.search(ours) or "Merger Agreement" in ours or "merger agreement" in ours):
        tm.status = "not_a_deal"
    tm.role, other = merger_role(ours, name)
    if tm.role == "acquirer":
        tm.target = other
    tm.cash = _mode(_cash_prices(ours)) or _mode(_cash_prices(allt))
    tm.ratio = _ratio(ours) or _ratio(allt)
    tm.cvr = bool(re.search(r"contingent value right", allt, re.I))
    tm.acquirer = _counterparty(allt) if tm.role != "acquirer" else name
    tm.expected_close, tm.close_text = _close_window(ours)
    mentioned = [x for x in mentioned_tickers(ours) if x not in tm.trading_symbols]
    if mentioned:
        tm.notes.append("other tickers mentioned: " + ",".join(mentioned[:4]))
    tm.counter_tickers = mentioned[:4]
    return tm


# --- tenders ------------------------------------------------------------------------------------
def parse_tender(texts: list[str], name: str = "", third_party: bool = False) -> Terms:
    allt = _flat(" \n ".join(texts))
    tm = Terms(kind="tender", role="bidder" if third_party else "issuer")
    m = re.search(rf"not (?:greater|more) than \$\s?({NUM}) (?:nor|or|and not|and) (?:less|lower) than \$\s?({NUM})", allt) or \
        re.search(rf"not (?:less|lower) than \$\s?({NUM}) (?:nor|and not|or|and) (?:greater|more|higher) than \$\s?({NUM})", allt)
    if m:
        a, b = _num(m.group(1)), _num(m.group(2))
        tm.price_low, tm.price_high = min(a, b), max(a, b)
    if tm.price_low is None:
        tm.cash = _mode(_cash_prices(allt))
    fin = re.search(rf"(?:has|have|had) accepted for (?:purchase|payment)[^.$]{{0,160}}?(?:at|for) (?:a (?:final )?(?:purchase )?price of )?"
                    rf"\$\s?({NUM})", allt) or \
        re.search(rf"(?:announc(?:ed|es|ing)) (?:the )?(?:final|preliminary) results[^$]{{0,400}}?\$\s?({NUM}) per (?:share|Share)", allt)
    if fin:
        tm.cash = _num(fin.group(1))
        tm.status = "completed"
        tm.notes.append("final or preliminary results")
    tm.odd_lot = bool(re.search(r"odd lot", allt, re.I) and re.search(r"(?:fewer than|less than) 100 (?:shares|Shares)|"
                                                                     r"odd lot (?:priority|holders?)", allt, re.I))
    m = re.search(rf"(?:up to|aggregate purchase price of up to|having an aggregate purchase price of (?:up to )?)\s+\$\s?({NUM})\s+(million|billion)", allt)
    if m:
        tm.tender_size_usd = _num(m.group(1)) * (1e9 if m.group(2) == "billion" else 1e6)
    m = re.search(rf"(?:will|shall|is scheduled to|is currently scheduled to) expire[^;]{{0,220}}?({DATE_RE})", allt) or \
        re.search(rf"({DATE_RE})[^;]{{0,80}}\(\s*(?:such date and time, )?(?:as (?:it )?may be extended[^)]*?)?the \"Expiration (?:Date|Time)\"", allt)
    if m and _date(m.group(1)):
        tm.expires = _date(m.group(1)).isoformat()
    if third_party:
        m = re.search(r"(?:offer to purchase|to purchase) all (?:of the )?(?:issued and )?outstanding shares of (?:common stock|"
                      r"Class [A-C] common stock|ordinary shares)[^,]{0,40}?,?\s*(?:par value [^,]+,\s*)?of\s+([A-Z][\w.&' ,-]{2,60}?)"
                      r"\s*(?:\(|,|\.)", allt)
        tm.target = m.group(1).strip(" ,") if m else None
    return tm


# --- liquidations -----------------------------------------------------------------------------
TAX_RE = re.compile(r"Section 33[12]|for (?:U\.S\. )?federal income tax purposes|within the meaning of Section 368|"
                    r"reorganization within the meaning", re.I)


OWN_LIQ_RE = re.compile(
    r"(?:approve|adopt|approved|adopted|approval of|adoption of)\s+(?:the\s+)?(?:Company's\s+)?(?:proposed\s+)?"
    r"Plan of (?:Complete\s+)?(?:Liquidation|Dissolution)|Dissolution Proposal|Liquidation Proposal|"
    r"(?:board of directors|Board) (?:has |unanimously )*(?:approved|adopted) (?:a|the) plan of (?:complete )?"
    r"(?:liquidation and dissolution|dissolution and liquidation|liquidation|dissolution)|"
    r"(?:initial|first|second|final) liquidating distribution", re.I)
BOILER_RE = re.compile(r"[Cc]hange (?:in|of) [Cc]ontrol|SpinCo|Spinco|[Ss]ubsidiar|Section 33[12]|federal income tax|"
                       r"Section 368|reorganization within|Trust Account|trust account|Business Combination|"
                       r"Agreement and Plan of Merger|Merger Agreement|Event of Default|bankruptcy", re.I)


def parse_liquidation(texts: list[str], name: str = "") -> Terms:
    allt = _flat(" \n ".join(texts))
    tm = Terms(kind="liquidation", role="issuer", trading_symbols=trading_symbols(texts[0] if texts else ""))
    if SPAC_NAME_RE.search(name or "") or (re.search(r"Trust Account", allt) and re.search(r"Business Combination", allt)):
        tm.status = "spac"
        return tm
    own = sum(1 for m in OWN_LIQ_RE.finditer(allt)
              if not BOILER_RE.search(allt[max(0, m.start() - 300): m.end() + 300]))
    boiler = clean = 0
    for m in re.finditer(r"plan of (?:complete )?(?:liquidation|dissolution)", allt, re.I):
        around = allt[max(0, m.start() - 300): m.end() + 200]
        if BOILER_RE.search(around):
            boiler += 1
        else:
            clean += 1
    if own == 0:
        tm.status = "not_a_deal" if boiler and not clean else "unverified"
        tm.notes.append("no sign the registrant itself is liquidating" if tm.status == "not_a_deal"
                        else "phrase found but the registrant's own plan was not confirmed")
    m = re.search(rf"(?:aggregate |total |cumulative )?(?:liquidating )?distributions?[^.$]{{0,100}}?(?:of|between|range of|"
                  rf"ranging from)\s+(?:approximately\s+)?\$\s?({NUM})\s*(?:and|to|-|–)\s*\$\s?({NUM})\s+per\s+(?:share|Share)", allt)
    if m:
        a, b = _num(m.group(1)), _num(m.group(2))
        tm.dist_low, tm.dist_high = min(a, b), max(a, b)
    else:
        m = re.search(rf"(?:estimated|expects? to (?:distribute|pay)|initial (?:liquidating )?distribution|"
                      rf"liquidating distribution)[^.$]{{0,100}}?\$\s?({NUM})\s+per\s+(?:share|Share)", allt)
        if m and not PAR_RE.search(allt[max(0, m.start() - 40): m.end() + 20]):
            tm.dist_low = tm.dist_high = _num(m.group(1))
    if re.search(r"(?:stockholders|shareholders) (?:approved|have approved|voted to approve) (?:the )?(?:Dissolution|Liquidation|"
                 r"plan|Plan|proposal to approve the dissolution)", allt):
        tm.notes.append("plan approved by holders")
    return tm


def parse(kind: str, texts: list[str], name: str = "", main_count: int = 2) -> Terms:
    """texts: the filing's main document first, then press releases (main_count counts both), then
    other exhibits such as the merger agreement."""
    if kind == "merger_agreement":
        return parse_merger(texts, name, main_count)
    if kind in ("odd_lot_tender", "dutch_tender", "third_party_tender"):
        return parse_tender(texts, name, third_party=kind == "third_party_tender")
    if kind == "liquidation":
        return parse_liquidation(texts, name)
    raise ValueError(kind)


# --- economics ----------------------------------------------------------------------------------
def deal_value(tm: Terms, acquirer_price: float | None = None) -> float | None:
    """Value per target share at today's prices (cash + ratio x acquirer price); low end for ranges."""
    if tm.kind == "liquidation":
        return tm.dist_low
    if tm.kind == "tender" and tm.price_low is not None:
        return tm.price_low
    if tm.ratio and acquirer_price:
        return (tm.cash or 0.0) + tm.ratio * acquirer_price
    if tm.ratio and not tm.cash:
        return None
    return tm.cash


def economics(tm: Terms, price: float, asof: dt.date, unaffected: float | None = None,
              acquirer_price: float | None = None, r: float = 0.04, default_days: int = 180) -> dict:
    """Spread, days to resolution, annualised return, downside to the unaffected price and the
    completion probability the market implies (linear between unaffected price and deal value)."""
    v = deal_value(tm, acquirer_price)
    out: dict = {"deal_value": v}
    if not v or not price:
        return out
    end = tm.expires or tm.expected_close
    days = (dt.date.fromisoformat(end) - asof).days if end else default_days
    assumed = end is None
    if tm.kind == "tender" and tm.expires:
        days += 5  # payment follows expiry
    if end and days < 0:
        # the stated date has passed but the deal still trades: an extension or a slipped close
        days, assumed = (30 if tm.kind == "tender" else 90), True
    days = max(days, 14)
    spread = v / price - 1
    out.update({"spread": spread, "days": days, "days_assumed": assumed,
                "ann_return": (1 + spread) ** (365 / days) - 1 if spread > -1 else None,
                "excess_vs_tbill": (1 + spread) ** (365 / days) - 1 - r if spread > -1 else None})
    if tm.kind == "tender" and tm.price_high:
        out["spread_high"] = tm.price_high / price - 1
    if unaffected and unaffected > 0:
        out["unaffected"] = unaffected
        out["downside"] = unaffected / price - 1
        if v > unaffected:
            out["implied_p_complete"] = min(1.0, max(0.0, (price - unaffected) / (v - unaffected)))
    return out


# --- litigation outcomes ---------------------------------------------------------------------
LIT_EVENT_RE = re.compile(
    r"jury (?:returned|rendered|reached|found|awarded|entered)[^.]{0,40}verdict|jury verdict|returned a verdict|"
    r"(?:final )?arbitra(?:l|tion) award|(?:tribunal|panel) (?:issued|rendered) (?:its |a |the )?(?:final )?award|"
    r"entered (?:a )?final judgment|final judgment in favor|Final Written Decision|"
    r"Court of Appeals for the Federal Circuit (?:affirmed|reversed|vacated|issued)|(?:affirmed|reversed|vacated) the "
    r"(?:jury|district court|judgment|verdict)", re.I)
FAVOR_RE = r"in (?:the )?(?:Company's|{al}'s)? ?favor|in favor of (?:the Company|{al})|awarded (?:the Company|{al})|" \
           r"awards (?:the Company|{al})|(?:the Company|{al}) (?:was|has been) awarded|(?:the Company|{al}) prevailed|" \
           r"(?:the Company|{al}) won|(?:brought|filed|commenced) by (?:the Company|{al})|win for (?:the Company|{al})"
AGAINST_RE = r"against (?:the Company|{al})\b|(?:the Company|{al}) (?:was|is) (?:ordered|required|liable) to pay|" \
             r"payable by (?:the Company|{al})|adverse (?:jury )?verdict|unfavorable (?:jury )?verdict|" \
             r"found (?:that )?(?:the Company|{al}) (?:had )?(?:infringed|breached|liable)"
DEFENSE_WIN_RE = r"no liability|did not infringe|none of (?:the Company's|{al}'s) products (?:commercially launched[^.]{0,40})?" \
                 r"infringe|revers(?:ed|ing) and dismiss|invalidated|in (?:the Company's|{al}'s) favor in reversing"
DEFENSE_WIN_RE = DEFENSE_WIN_RE.replace("{0,40}", "{{0,40}}")
FUNDER_RE = re.compile(r"litigation (?:funding|finance|funder)|third[- ]party (?:litigation )?funding|Burford|Omni Bridgeway|"
                       r"Parabellum|LCM|Longford Capital|Fortress Investment|Bench Walk|Harbour Litigation", re.I)
EARNINGS_RE = re.compile(r"(?:first|second|third|fourth) quarter (?:20\d\d )?(?:financial )?results|reports? (?:fiscal )?"
                         r"(?:Q[1-4]|quarterly|full[- ]year)|Adjusted EBITDA|earnings per share", re.I)


ENFORCE_RE = re.compile(r"(?:complaint|lawsuit|action|suit)[^.]{0,160}?(?:specific performance|to (?:compel|enforce|require)"
                        r"[^.]{0,80}?(?:merger|Merger Agreement|the transaction|consummat|close))|"
                        r"rejects?[^.]{0,40}purported termination|purported termination of the (?:Merger Agreement|merger)", re.I)


@dataclass
class Litigation:
    fresh: bool = False                 # the filing announces the ruling (not a recap in an earnings release)
    direction: str = "unknown"          # favorable | adverse | defense_win | unknown
    event: str = ""                     # the phrase that matched
    amount_usd: float | None = None     # largest dollar figure next to the ruling
    funder: bool = False                # litigation funding mentioned: the company's net share is lower
    appeal: bool = False
    snippet: str = ""
    deal_price: float | None = None     # deal-enforcement suits: the per-share price the target is suing for

    def to_dict(self) -> dict:
        return {k: v for k, v in asdict(self).items() if v not in (None, "", False)}


def _amounts(seg: str) -> list[float]:
    out = []
    for m in re.finditer(rf"\$\s?({NUM})\s*(million|billion)", seg):
        out.append(_num(m.group(1)) * (1e9 if m.group(2) == "billion" else 1e6))
    for m in re.finditer(r"\$\s?(\d{1,3}(?:,\d{3}){2,})(?:\.\d+)?", seg):
        out.append(_num(m.group(1)))
    return out


def parse_litigation(texts: list[str], name: str = "", main_count: int = 2) -> Litigation:
    ours = _flat(" \n ".join(texts[:main_count]))
    lit = Litigation()
    body = ours[ours.find("Item "):] if "Item " in ours else ours
    enf = ENFORCE_RE.search(body[:6000])
    if enf and not EARNINGS_RE.search(body[:2500]):
        # a target suing its buyer to close (or for damages) after a contested termination
        lit.fresh, lit.event, lit.direction = True, "deal enforcement suit", "pending"
        lit.deal_price = _mode(_cash_prices(_flat(" \n ".join(texts))))
        lit.snippet = body[max(0, enf.start() - 400): enf.end() + 400]
        lit.funder = bool(FUNDER_RE.search(ours))
        return lit
    m = LIT_EVENT_RE.search(body)
    if not m:
        return lit
    al = "|".join(re.escape(a) for a in _aliases(ours, name) if a != "the Company") or "the Company"
    head = body[:4000]
    lit.fresh = bool(LIT_EVENT_RE.search(head)) and not EARNINGS_RE.search(head[:2500])
    lit.event = m.group(0)[:80]
    seg = body[max(0, m.start() - 700): m.end() + 900]
    lit.snippet = seg[600:1400]
    zone = seg + " " + head
    fav = len(re.findall(FAVOR_RE.format(al=al), zone))
    adv = len(re.findall(AGAINST_RE.format(al=al), zone))
    # "verdict in favor of <someone else>" when the company is not named as the winner
    adv += len(re.findall(rf"(?:verdict|judgment|award) in favor of (?!the Company|{al})[A-Z]", zone))
    dwin = len(re.findall(DEFENSE_WIN_RE.format(al=al), zone))
    if dwin and dwin >= adv:
        lit.direction = "defense_win"
    elif fav > adv:
        lit.direction = "favorable"
    elif adv > fav:
        lit.direction = "adverse"
    amts = _amounts(seg)
    lit.amount_usd = max(amts) if amts else None
    lit.funder = bool(FUNDER_RE.search(ours))
    lit.appeal = bool(re.search(r"appeal|post-trial motion|JMOL|new trial", seg, re.I))
    return lit


# --- break-risk features (announcement 8-K and press release) -----------------------------------
REGULATORS = {
    "hsr": r"Hart-Scott-Rodino|HSR Act",
    "cfius": r"\bCFIUS\b|Committee on Foreign Investment",
    "eu": r"European Commission|EU Merger Regulation",
    "china": r"\bSAMR\b|State Administration for Market Regulation|People's Republic of China",
    "uk": r"Competition and Markets Authority|National Security and Investment",
    "bank": r"Federal Reserve|Board of Governors|Comptroller of the Currency|\bFDIC\b|\bOCC\b|bank regulatory",
    "insurance": r"Department of Insurance|insurance regulator|Form A\b|insurance regulatory",
    "fcc": r"\bFCC\b|Federal Communications Commission",
    "energy": r"\bFERC\b|Nuclear Regulatory|Public Utilit(?:y|ies) Commission|Public Service Commission",
    "gaming": r"gaming (?:approvals|authorities|regulators|licen)",
    "foreign_other": r"foreign (?:antitrust|competition|investment)|competition laws? of|antitrust laws of",
    "state_money": r"money transmitter|Department of Financial Protection|banking department",
}


def _usd(seg: str) -> float | None:
    m = re.search(rf"\$\s?({NUM})\s*(million|billion)?", seg)
    if not m:
        return None
    return _num(m.group(1)) * {"million": 1e6, "billion": 1e9}.get(m.group(2) or "", 1.0)


def deal_features(texts: list[str], name: str = "", main_count: int = 2) -> dict:
    """Facts that might bear on whether a merger closes, read from the announcement 8-K and
    press release. Missing means not found, not absent."""
    t = _flat(" \n ".join(texts[:main_count]))
    f: dict = {}
    for k, p in REGULATORS.items():
        f[f"reg_{k}"] = bool(re.search(p, t))
    f["n_regulators"] = sum(f[k] for k in f if k.startswith("reg_") and k != "reg_hsr")
    # termination fees: who pays decides which fee it is
    for m in re.finditer(r"termination fee[^.]{0,40}?(?:of|equal to|in the amount of)\s+(?:approximately\s+)?\$[^;]{0,30}", t, re.I):
        amt = _usd(m.group(0))
        ctx = t[max(0, m.start() - 250): m.start() + 60]
        reverse = bool(re.search(r"reverse termination|(?:Parent|Buyer|Purchaser|Acquir\w+)\s+(?:will|would|shall|may|must)"
                                 r"(?: be required to)?\s+pay|payable by (?:Parent|Buyer|Purchaser)|"
                                 r"pay (?:to )?the Company", ctx))
        key = "reverse_fee_usd" if reverse else "target_fee_usd"
        if amt and key not in f:
            f[key] = amt
    m = re.search(rf"(?:Outside Date|End Date|Termination Date)[^.]{{0,120}}?({DATE_RE})", t) or \
        re.search(rf"(?:not (?:been )?(?:consummated|completed) (?:on or )?(?:before|by))\s+({DATE_RE})", t)
    if m and _date(m.group(1)):
        f["outside_date"] = _date(m.group(1)).isoformat()
    f["no_financing_condition"] = bool(re.search(r"not (?:subject to|conditioned (?:on|upon)) (?:any |a )?financing|"
                                                 r"no financing condition|without a financing condition", t, re.I))
    f["debt_commitment"] = bool(re.search(r"debt commitment letter|Debt Financing", t))
    f["equity_commitment"] = bool(re.search(r"equity commitment letter|Equity Financing|limited guarantee|Limited Guarantee", t))
    f["go_shop"] = bool(re.search(r"go-shop|\"Go-Shop|solicitation period|Window Shop", t, re.I))
    f["majority_of_minority"] = bool(re.search(r"majority of the (?:outstanding )?(?:shares|votes)[^.]{0,80}?not (?:owned|held)|"
                                               r"majority[- ]of[- ](?:the[- ])?minority|unaffiliated (?:stock|share)holders", t, re.I))
    m = re.search(r"(?:voting|support|tender and support) agreements?[^.]{0,250}?(?:approximately\s+)?(\d{1,2}(?:\.\d+)?)\s?%", t, re.I) or \
        re.search(r"(?:approximately\s+)?(\d{1,2}(?:\.\d+)?)\s?%[^.]{0,200}?(?:voting|support) agreements?", t, re.I)
    if m:
        f["support_pct"] = float(m.group(1))
    f["tender_offer"] = bool(re.search(r"\btender offer\b|\bthe Offer\b", t))
    f["private_equity"] = f["equity_commitment"] or bool(re.search(
        r"funds? (?:managed|advised) by|affiliates? of (?:funds|investment funds)|(?:Capital|Equity) Partners|"
        r"private equity|take-private|take private", t, re.I))
    f["management_rollover"] = bool(re.search(r"[Rr]ollover|management (?:buyout|group)|Buyer Group|founder", t))
    f["unsolicited_history"] = bool(re.search(r"(?:received|following|after|in response to) (?:an? |the )?unsolicited|hostile|"
                                              r"bidding war|competing (?:bid|offer) (?:from|by)", t, re.I))
    f["foreign_buyer"] = bool(re.search(r"\b(?:plc|N\.V\.|S\.A\.|AG|GmbH|S\.p\.A\.|Ltd\.|Limited|K\.K\.|SE|ASA|AB)\b"
                                        r"[^.]{0,60}?\(\s*\"(?:Parent|Buyer|Purchaser|Acquiror)", t))
    f["ticking_fee"] = bool(re.search(r"ticking fee", t, re.I))
    f["appraisal"] = bool(re.search(r"appraisal rights", t, re.I))
    m = re.search(r"(?:premium of|represents a premium of)\s+(?:approximately\s+)?(\d{1,3}(?:\.\d+)?)\s?%", t)
    if m:
        f["stated_premium"] = float(m.group(1)) / 100
    m = re.search(r"(?:equity value|transaction value|enterprise value|valued at|total value)[^.$]{0,60}?\$\s?(" + NUM + r")\s*(million|billion)", t, re.I)
    if m:
        f["stated_value_usd"] = _num(m.group(1)) * (1e9 if m.group(2).lower() == "billion" else 1e6)
    return f


# --- proxy / offer-document prices ----------------------------------------------------------------
UNAFFECTED_KEY = re.compile(r"last (?:full )?trading day (?:immediately )?(?:prior to|before|preceding)[^.]{0,160}?"
                            r"(?:announc|execution|signing|public disclosure|press release)", re.I)
LATEST_KEY = re.compile(r"(?:latest|last|most recent) practicable (?:trading )?(?:date|day)|"
                        r"last (?:full )?trading day (?:prior to|before) (?:the )?(?:date of (?:this|the)|commencement|filing|mailing|"
                        r"printing)", re.I)


def _date_and_price(t: str, m: re.Match, lo: float | None = None, hi: float | None = None) -> tuple[str, float] | None:
    """The date and share price stated around a key phrase ('On <date>, the last trading day ...
    the closing price was $X' or 'the closing price on <date>, the last trading day ..., was $X')."""
    win_before, win_after = t[max(0, m.start() - 300): m.start()], t[m.end(): m.end() + 400]
    dates = [_date(x) for x in re.findall(DATE_RE, win_before)][-1:] + [_date(x) for x in re.findall(DATE_RE, win_after)][:1]
    dates = [d for d in dates if d]
    if not dates:
        return None
    for seg in (win_after, win_before[::-1]):
        nums = re.findall(rf"\$\s?({NUM})", seg if seg is win_after else win_before)
        nums = nums if seg is win_after else nums[::-1]
        for x in nums:
            v = _num(x)
            if v <= 0 or (lo and v < lo) or (hi and v > hi):
                continue
            return dates[0].isoformat(), v
    return None


def proxy_prices(text: str, deal_value: float | None = None) -> dict:
    """Last close before the announcement and the close on the latest practicable date, as the
    merger proxy (or offer document) states them. With a deal value, prices far from it are
    ignored (they are usually the offer price or a per-share figure from elsewhere)."""
    t = _flat(text)
    out: dict = {}
    lo, hi = (deal_value * 0.25, deal_value * 1.05) if deal_value else (None, None)
    for m in UNAFFECTED_KEY.finditer(t):
        r = _date_and_price(t, m, lo, hi)
        if r and (not deal_value or r[1] != deal_value):
            out["unaffected_date"], out["unaffected"] = r
            break
    for m in LATEST_KEY.finditer(t):
        r = _date_and_price(t, m, deal_value * 0.6 if deal_value else None, deal_value * 1.15 if deal_value else None)
        if r:
            out["latest_date"], out["latest"] = r
            break
    return out
