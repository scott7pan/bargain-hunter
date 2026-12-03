"""Idea flow: US-listed tickers discussed by the newsletters you subscribe to
on Substack (read from your public profile) and any extra feeds in
research/watchlist.yaml. Each mention goes through the same research and
valuation as quantitative candidates."""
from __future__ import annotations

import datetime as dt
from collections import defaultdict

from pathlib import Path

import yaml

from ..data import feeds
from ..util import ROOT
from .base import Candidate, Context, clip01, screen
from .smart_money import load_watchlist

Q = ["Summarise the writer's thesis in 3 bullets; which facts can be verified in filings?",
     "Is it already priced in (move since the post, how widely the idea is pitched elsewhere)?",
     "What would make the writer wrong?"]


@screen("idea_flow")
def run(ctx: Context) -> list[Candidate]:
    p = ctx.cfg.module("idea_flow")
    wl = load_watchlist()
    sub = wl.get("substack") or {}
    sources = feeds.substack_publications(ctx.http, sub["handle"]) if sub.get("handle") else []
    have = {x["feed"].rstrip("/") for x in sources}
    sources += [{"name": u.split("//")[-1].split("/")[0], "feed": u} for u in sub.get("extra_feeds") or []
                if u.rstrip("/") not in have]
    ctx.shared["idea_flow_sources"] = [s["name"] for s in sources]
    valid = set(ctx.tickers["ticker"])
    cut = ctx.asof - dt.timedelta(days=int(p.get("lookback_days", 4)))
    mentions: dict[str, list[dict]] = defaultdict(list)
    for s in sources:
        for it in feeds.fetch_feed(ctx.http, s["feed"], s["name"]):
            if it.published and it.published < cut:
                continue
            title_t = feeds.extract_tickers(it.title, valid)
            body_t = feeds.extract_tickers(it.summary[:20000], valid, min_bare_count=2)
            # tickers in the title (or the only ticker in the post) are the subject; skip passing mentions
            subject = title_t or (body_t if len(body_t) <= 2 else [])
            for t in subject[:2]:
                mentions[t].append({"source": s["name"], "title": it.title, "link": it.link,
                                    "published": str(it.published)})
    # Newsletters on substack.com block GitHub's servers; the morning research task
    # sweeps them and queues tickers in research/requests.yaml for tonight's packs.
    req = Path(ROOT / "research" / "requests.yaml")
    if req.exists():
        for r in yaml.safe_load(req.read_text()) or []:
            try:
                d = dt.date.fromisoformat(str(r.get("date")))
            except ValueError:
                continue
            t = str(r.get("ticker", "")).upper().replace(".", "-")
            if t in valid and d >= cut - dt.timedelta(days=2):
                mentions[t].append({"source": r.get("source", "request"), "title": r.get("title", ""),
                                    "link": r.get("link", ""), "published": str(d), "note": r.get("note", "")})
    out = []
    for t, ms in mentions.items():
        n_src = len({m["source"] for m in ms})
        name = ctx.tickers.loc[ctx.tickers["ticker"] == t, "name"]
        out.append(Candidate(
            module="idea_flow", key=f"{t}-{ms[0]['published']}", tickers=[t], cik=ctx.cik_for(t),
            name=str(name.iloc[0]) if len(name) else t, subtype="newsletter_mention",
            score=clip01(0.45 + 0.1 * (n_src - 1)),
            headline=f"{ms[0]['source']}: \"{ms[0]['title'][:100]}\" ({ms[0]['published']})"
                     + (f" +{n_src - 1} more newsletters" if n_src > 1 else ""),
            metrics={"mentions": ms}, links=[m["link"] for m in ms][:3], questions=Q,
            instruments=["stock", "leaps", "cash_secured_put"]))
    out.sort(key=lambda c: c.score, reverse=True)
    return out[: int(p.get("top_n", 10))]
