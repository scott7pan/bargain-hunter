"""RSS/Atom feeds (Substack newsletters, short-seller research sites) and
ticker extraction from free text."""
from __future__ import annotations

import datetime as dt
import email.utils
import html
import re
import xml.etree.ElementTree as ET
from dataclasses import dataclass

from ..util import log
from .http import BROWSER_UA, Http, HttpError


@dataclass
class FeedItem:
    source: str
    title: str
    link: str
    published: dt.date | None
    summary: str


def _date(s: str | None) -> dt.date | None:
    if not s:
        return None
    s = s.strip()
    try:
        return email.utils.parsedate_to_datetime(s).date()       # RSS: RFC 822
    except (TypeError, ValueError):
        pass
    try:
        return dt.datetime.fromisoformat(s.replace("Z", "+00:00")).date()  # Atom: ISO 8601
    except ValueError:
        return None


def _text(el: ET.Element | None) -> str:
    if el is None:
        return ""
    raw = "".join(el.itertext()) if len(el) else (el.text or "")
    return html.unescape(re.sub(r"<[^>]+>", " ", raw)).strip()


def parse_feed(body: bytes, source: str) -> list[FeedItem]:
    try:
        root = ET.fromstring(body)
    except ET.ParseError:
        return []
    items: list[FeedItem] = []
    # RSS 2.0
    for it in root.iter("item"):
        items.append(FeedItem(source, _text(it.find("title")), _text(it.find("link")),
                              _date(_text(it.find("pubDate"))),
                              _text(it.find("{http://purl.org/rss/1.0/modules/content/}encoded"))
                              or _text(it.find("description"))))
    # Atom
    ns = "{http://www.w3.org/2005/Atom}"
    for it in root.iter(f"{ns}entry"):
        link = it.find(f"{ns}link")
        items.append(FeedItem(source, _text(it.find(f"{ns}title")),
                              link.get("href", "") if link is not None else "",
                              _date(_text(it.find(f"{ns}published")) or _text(it.find(f"{ns}updated"))),
                              _text(it.find(f"{ns}content")) or _text(it.find(f"{ns}summary"))))
    return items


def fetch_feed(http: Http, url: str, source: str) -> list[FeedItem]:
    try:
        body = http.get(url, ttl=3 * 3600, headers={"User-Agent": BROWSER_UA,
                                                     "Accept": "application/rss+xml, application/xml, */*"})
    except HttpError as e:
        log.info("feed %s unavailable: %s", source, str(e)[:120])
        return []
    return parse_feed(body or b"", source)


def substack_publications(http: Http, handle: str) -> list[dict]:
    """Newsletters a Substack user subscribes to (public profile), with feed URLs."""
    handle = handle.lstrip("@")
    try:
        j = http.get_json(f"https://substack.com/api/v1/user/{handle}/public_profile", ttl=12 * 3600,
                          headers={"User-Agent": BROWSER_UA, "Accept": "application/json"})
    except HttpError as e:
        log.warning("substack profile %s unavailable: %s", handle, e)
        return []
    out = []
    for s in (j or {}).get("subscriptions") or []:
        pub = s.get("publication") or {}
        dom = pub.get("custom_domain") or (f"{pub['subdomain']}.substack.com" if pub.get("subdomain") else None)
        if dom:
            out.append({"name": pub.get("name") or dom, "feed": f"https://{dom}/feed"})
    return out


# --- tickers in free text --------------------------------------------------------------
EXCH = r"(?:NYSE(?:\s?American|\s?Arca|\s?MKT)?|NASDAQ|Nasdaq|NasdaqGS|NasdaqGM|NasdaqCM|AMEX|Cboe|OTC(?:QX|QB)?)"
PATTERNS = [
    re.compile(r"\$([A-Z]{1,5}(?:[.\-][A-Z])?)\b"),                             # $ABC
    re.compile(rf"\(\s*{EXCH}\s*:\s*([A-Z]{{1,5}}(?:[.\-][A-Z])?)\s*\)"),       # (NYSE: ABC)
    re.compile(rf"\b{EXCH}\s*:\s*([A-Z]{{1,5}}(?:[.\-][A-Z])?)\b"),             # NYSE: ABC
    re.compile(r"\b[Tt]icker:?\s+([A-Z]{1,5}(?:[.\-][A-Z])?)\b"),               # ticker ABC
]
BARE = re.compile(r"\(([A-Z]{2,5})\)")                                          # Company (ABC)
STOP = {"CEO", "CFO", "COO", "CTO", "IPO", "ETF", "SEC", "FDA", "EPS", "FCF", "NAV", "USD", "EUR", "GDP", "ESG",
        "EBIT", "ROIC", "ROE", "ROA", "AI", "AUM", "LTM", "TTM", "YOY", "QOQ", "IRR", "DCF", "EV", "PE", "PB",
        "M&A", "LBO", "SPAC", "REIT", "BDC", "CEF", "IR", "PR", "US", "UK", "EU", "FY", "Q", "ADR", "OTC",
        "NYSE", "DOJ", "FTC", "HSR", "CFIUS", "LLC", "LP", "INC", "PLC", "AGM", "EGM", "NOL", "CVR", "ATM"}


def extract_tickers(text: str, valid: set[str], allow_bare: bool = True, min_bare_count: int = 1) -> list[str]:
    """Tickers mentioned in text, validated against listed symbols. Explicit forms
    ($ABC, NYSE: ABC) always count; bare "(ABC)" needs min_bare_count occurrences
    of the symbol as a word, to avoid acronyms that happen to be tickers."""
    found: list[str] = []
    for pat in PATTERNS:
        for m in pat.findall(text or ""):
            t = m.replace(".", "-").upper()
            if t in valid and t not in STOP and t not in found:
                found.append(t)
    if allow_bare:
        for m in BARE.findall(text or ""):
            if m in valid and m not in STOP and m not in found:
                if min_bare_count <= 1 or len(re.findall(rf"\b{m}\b", text)) >= min_bare_count:
                    found.append(m)
    return found
