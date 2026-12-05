"""Command line.

  python -m bargain_hunter run [--only value,vol] [--date YYYY-MM-DD]   nightly screens + packs
  python -m bargain_hunter pack TICKER [--module value]                ad-hoc research pack
  python -m bargain_hunter value --dist d.json [--chain c.csv]         price structures vs a view
  python -m bargain_hunter rdcf --price P --shares N --fcf F           growth implied by the price
  python -m bargain_hunter alerts [--watchdog] [--dry-run]             send Telegram alerts
  python -m bargain_hunter track [--dry-run]                           weekly scorecard
  python -m bargain_hunter smoke                                       probe all data sources
  python -m bargain_hunter status [--date YYYY-MM-DD]                  scan/research state as JSON
  python -m bargain_hunter replay TICKER --start D --end D [--out DIR] point-in-time case replay
  python -m bargain_hunter cases [--list] [--force] [--only ID,ID]     replay pending case-inbox entries
"""
from __future__ import annotations

import argparse
import datetime as dt
import json
import sys

from .config import load_config
from .util import QUEUE, setup_logging


def main(argv: list[str] | None = None) -> int:
    argv = list(sys.argv[1:] if argv is None else argv)
    if argv and argv[0] == "value":
        from .valuation.cli import main as vmain
        return vmain(argv[1:])
    if argv and argv[0] == "rdcf":
        from .valuation.rdcf import main as rmain
        return rmain(argv[1:])
    ap = argparse.ArgumentParser(prog="bargain_hunter")
    ap.add_argument("--log", default="INFO")
    sub = ap.add_subparsers(dest="cmd", required=True)
    r = sub.add_parser("run")
    r.add_argument("--only")
    r.add_argument("--date")
    r.add_argument("--no-packs", action="store_true")
    pk = sub.add_parser("pack")
    pk.add_argument("ticker")
    pk.add_argument("--module", default="adhoc")
    a = sub.add_parser("alerts")
    a.add_argument("--watchdog", action="store_true")
    a.add_argument("--dry-run", action="store_true")
    t = sub.add_parser("track")
    t.add_argument("--dry-run", action="store_true")
    sub.add_parser("smoke")
    st = sub.add_parser("status")
    st.add_argument("--date")
    rp = sub.add_parser("replay")
    rp.add_argument("ticker")
    rp.add_argument("--start", required=True)
    rp.add_argument("--end", required=True)
    rp.add_argument("--out")
    rp.add_argument("--cik", type=int)
    rp.add_argument("--no-lookalikes", action="store_true")
    cs = sub.add_parser("cases")
    cs.add_argument("--list", action="store_true")
    cs.add_argument("--force", action="store_true")
    cs.add_argument("--only")
    cs.add_argument("--scoreboard", action="store_true", help="only rebuild SCOREBOARD.md")
    cs.add_argument("--ids", action="store_true", help="print the case ids that would be replayed")
    sm = sub.add_parser("deal-samples", help="dump raw deal filings for parser development")
    sm.add_argument("--start", required=True)
    sm.add_argument("--end", required=True)
    sm.add_argument("--out", default="deal_samples.jsonl.gz")
    sm.add_argument("--limit", type=int, default=200)
    sm.add_argument("--kind", default="deals", choices=["deals", "litigation"])
    sd = sub.add_parser("deal-study", help="historical returns of hard-FV deals (mergers, odd-lot tenders)")
    sd.add_argument("--start", required=True)
    sd.add_argument("--end", required=True)
    sd.add_argument("--out", default="deal_study.json")
    hh = sub.add_parser("deal-history", help="merger announcements with features, outcomes and proxy prices")
    hh.add_argument("--start", required=True)
    hh.add_argument("--end", required=True)
    hh.add_argument("--out", default="deal_history.jsonl.gz")
    hh.add_argument("--relabel", help="re-label an existing announcements file instead of collecting")
    sub.add_parser("deal-model", help="run the pre-registered merger break-risk test on research/studies/deals")
    args = ap.parse_args(argv)
    setup_logging(args.log)
    cfg = load_config()

    if args.cmd == "run":
        from .pipeline.run import nightly
        res = nightly(cfg, dt.date.fromisoformat(args.date) if args.date else None,
                      args.only.split(",") if args.only else None, args.no_packs)
        print(json.dumps({k: v for k, v in res.items() if k != "modules"}, indent=2))
        errors = {k: v for k, v in res["modules"].items() if v.get("status") == "error"}
        if errors:
            print("module errors:", json.dumps({k: v["error"] for k, v in errors.items()}, indent=2))
        return 0
    if args.cmd == "pack":
        from .data import prices as px
        from .pipeline import packs
        from .pipeline.run import build_context
        from .screens.base import Candidate
        from .util import dump_json, load_json
        ctx = build_context(cfg, update=False)
        tk = args.ticker.upper().replace(".", "-")
        if ctx.store.history(tk).empty:   # never seeded: fetch its history now
            ctx.store.upsert_prices(px.yf_history([tk]))
        c = Candidate(module=args.module, key=tk, tickers=[tk], name=tk, headline="ad-hoc request",
                      score=1.0, cik=ctx.cik_for(tk),
                      questions=["Full research: thesis, fair value distribution, best instrument."],
                      instruments=["stock", "leaps", "cash_secured_put", "call_vertical"])
        u = ctx.universe[ctx.universe["ticker"] == tk]
        if not u.empty:
            c.name = str(u.iloc[0]["name"])
        qdir = QUEUE / f"adhoc-{ctx.asof.isoformat()}"
        path = packs.build(ctx, c, [], qdir)
        idx = load_json(qdir / "index.json", {"date": f"adhoc-{ctx.asof.isoformat()}", "items": []})
        idx["items"] = [i for i in idx["items"] if i["id"] != c.id] + [{
            "id": c.id, "slug": c.slug, "module": c.module, "subtype": "adhoc", "tickers": c.tickers,
            "name": c.name, "score": 1.0, "headline": "ad-hoc request",
            "pack": f"research/queue/{qdir.name}/{c.slug}/pack.md", "status": "pending"}]
        dump_json(idx, qdir / "index.json")
        ctx.store.close()
        print(path)
        return 0
    if args.cmd in ("alerts", "track"):
        from .pipeline.telegram import Telegram
        tg = Telegram(cfg.telegram_token, cfg.telegram_chat, dry_run=args.dry_run)
        if args.cmd == "alerts":
            from .pipeline.alerts import send
            print(json.dumps(send(cfg, tg, watchdog=args.watchdog)))
        else:
            from .pipeline.tracker import run as track
            print(json.dumps(track(cfg, tg)))
        return 0
    if args.cmd == "status":
        print(json.dumps(scan_status(dt.date.fromisoformat(args.date) if args.date else None), indent=2))
        return 0
    if args.cmd == "replay":
        from .replay.case import run_case
        res = run_case(args.ticker, dt.date.fromisoformat(args.start), dt.date.fromisoformat(args.end),
                       out=args.out, cik=args.cik, lookalikes=not args.no_lookalikes)
        print(json.dumps(res["summary"], indent=2))
        return 0
    if args.cmd == "cases":
        from .replay import cases
        only = args.only.upper().split(",") if args.only else None
        if args.list:
            print(json.dumps(cases.listing(), indent=2))
        elif args.ids:
            print(" ".join(it["id"] for it in cases.to_run(args.force, only)))
        elif args.scoreboard:
            print(cases.write_scoreboard())
        else:
            print(json.dumps(cases.run_pending(args.force, only, cfg), indent=2))
        return 0
    if args.cmd == "deal-model":
        from .deals.break_model import main as model_main
        from .util import ROOT
        model_main(ROOT / "research" / "studies")
        return 0
    if args.cmd == "deal-history":
        from pathlib import Path
        from .deals.history import run as history_run
        history_run(dt.date.fromisoformat(args.start), dt.date.fromisoformat(args.end), Path(args.out), cfg.sec_user_agent,
                    relabel=Path(args.relabel) if args.relabel else None)
        return 0
    if args.cmd == "deal-study":
        from pathlib import Path
        from .deals.study import run as study_run
        study_run(dt.date.fromisoformat(args.start), dt.date.fromisoformat(args.end), Path(args.out), cfg.sec_user_agent)
        return 0
    if args.cmd == "deal-samples":
        from pathlib import Path
        from .data.http import Http
        from .data.sec import SEC
        from .deals.samples import collect
        collect(SEC(Http(cfg.sec_user_agent)), dt.date.fromisoformat(args.start), dt.date.fromisoformat(args.end),
                Path(args.out), args.limit, args.kind)
        return 0
    if args.cmd == "smoke":
        from .pipeline.smoke import run as smoke
        res = smoke(cfg)
        bad = [k for k, v in res.items() if isinstance(v, dict) and v.get("ok") is False]
        print(json.dumps({"failed": bad}, indent=2))
        return 0
    return 1


def scan_status(asof: dt.date | None = None) -> dict:
    """Where the pipeline stands: which close the scan should cover and what research is pending."""
    from .util import VERDICTS, last_trading_day, load_json
    day = last_trading_day(asof).isoformat()
    qdir = QUEUE / day
    idx = load_json(qdir / "index.json", None)
    pending = []
    for d in sorted(p for p in QUEUE.glob("*") if p.is_dir()):
        i = load_json(d / "index.json", None)
        if not i:
            continue
        if d.name.startswith("adhoc-"):
            n = sum(1 for it in i.get("items", []) if it.get("status") == "pending")
            if n:
                pending.append({"queue": d.name, "items": n})
        elif not (VERDICTS / d.name / "_done.json").exists():
            pending.append({"queue": d.name, "items": len(i.get("items", []))})
    return {"expected_scan": day, "scan_done": idx is not None,
            "scan_items": len(idx.get("items", [])) if idx else 0,
            "research_done": (VERDICTS / day / "_done.json").exists(), "pending": pending}


if __name__ == "__main__":
    raise SystemExit(main())
