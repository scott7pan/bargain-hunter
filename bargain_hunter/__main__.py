"""Command line.

  python -m bargain_hunter run [--only value,vol] [--date YYYY-MM-DD]   nightly screens + packs
  python -m bargain_hunter pack TICKER [--module value]                ad-hoc research pack
  python -m bargain_hunter value --dist d.json [--chain c.csv]         price structures vs a view
  python -m bargain_hunter rdcf --price P --shares N --fcf F           growth implied by the price
  python -m bargain_hunter alerts [--watchdog] [--dry-run]             send Telegram alerts
  python -m bargain_hunter track [--dry-run]                           weekly scorecard
  python -m bargain_hunter smoke                                       probe all data sources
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
    if args.cmd == "smoke":
        from .pipeline.smoke import run as smoke
        res = smoke(cfg)
        bad = [k for k, v in res.items() if isinstance(v, dict) and v.get("ok") is False]
        print(json.dumps({"failed": bad}, indent=2))
        return 0
    return 1


if __name__ == "__main__":
    raise SystemExit(main())
