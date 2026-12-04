"""Case library: replay what's pending in research/cases/inbox.yaml, report status, and keep the
scoreboard (what the scan catches, at what price, and how noisy each rule is)."""
from __future__ import annotations

import datetime as dt
import traceback
from pathlib import Path

import yaml

from ..config import Config, load_config
from ..util import dump_json, load_json, log, pct
from .case import CASES, run_case


def load_inbox(path: Path | None = None) -> list[dict]:
    p = path or CASES / "inbox.yaml"
    items = yaml.safe_load(p.read_text()) if p.exists() else []
    out = []
    for it in items or []:
        if not it or not it.get("ticker") or not it.get("start") or not it.get("end"):
            continue
        it = dict(it)
        it["id"] = str(it.get("id") or it["ticker"]).upper()
        it["start"], it["end"] = str(it["start"]), str(it["end"])
        out.append(it)
    return out


def status(it: dict) -> str:
    d = CASES / it["id"]
    rep = load_json(d / "replay.json", None)
    if (d / "error.json").exists() and rep is None:
        return "error"
    if rep is None or rep["summary"]["window"] != [it["start"], it["end"]]:
        return "pending replay"
    return "studied" if (d / "case.md").exists() else "replayed"


def to_run(force: bool = False, only: list[str] | None = None) -> list[dict]:
    return [it for it in load_inbox() if (not only or it["id"] in only)
            and (force or status(it) in ("pending replay", "error"))]


def run_pending(force: bool = False, only: list[str] | None = None, cfg: Config | None = None) -> dict:
    cfg = cfg or load_config()
    done, failed = [], []
    for it in to_run(force, only):
        d = CASES / it["id"]
        try:
            run_case(it["ticker"], dt.date.fromisoformat(it["start"]), dt.date.fromisoformat(it["end"]),
                     out=d, cik=it.get("cik"), cfg=cfg)
            (d / "error.json").unlink(missing_ok=True)
            done.append(it["id"])
        except BaseException as e:  # SystemExit from a bad ticker must not stop the batch
            if isinstance(e, KeyboardInterrupt):
                raise
            log.error("case %s failed: %s", it["id"], e)
            d.mkdir(parents=True, exist_ok=True)
            dump_json({"error": str(e), "trace": traceback.format_exc()[-3000:],
                       "when": dt.datetime.now(dt.timezone.utc).isoformat()}, d / "error.json")
            failed.append(it["id"])
    write_scoreboard()
    return {"replayed": done, "failed": failed}


def expectations() -> list[dict]:
    p = CASES / "expectations.yaml"
    return (yaml.safe_load(p.read_text()) or []) if p.exists() else []


def write_scoreboard() -> Path:
    """research/cases/SCOREBOARD.md: per case, the first live and proposed signal and how much of the
    move was left; per rule, the lookalike precision; then the regression expectations."""
    rows, lk_rows, exp_rows = [], [], []
    inbox = load_inbox()
    for it in inbox:
        rep = load_json(CASES / it["id"] / "replay.json", None)
        st = status(it)
        if rep is None:
            rows.append(f"| {it['id']} | {st} | | | | |")
            continue
        s = rep["summary"]
        low, peak = s.get("window_low"), s.get("window_peak")
        move = f"${low[1]:.2f} → ${peak[1]:.2f} ({peak[1] / low[1]:.1f}x)" if low and peak and low[1] else "no prices"

        def first(kind: str) -> str:
            sigs = [(v["first"], k, v) for k, v in s["signals"].items()
                    if v["kind"] == kind and k != "universe:in_universe"]
            if not sigs:
                return "none"
            f, k, v = min(sigs)
            left = (f", {peak[1] / v['close_at_first']:.1f}x left to peak"
                    if peak and v.get("close_at_first") else "")
            return f"{k.split(':', 1)[1]} {f}" + (f" @ ${v['close_at_first']:.2f}" if v.get("close_at_first") else "") + left

        uni = s["signals"].get("universe:in_universe", {}).get("first", "never")
        rows.append(f"| {it['id']} | {st} | {move} | {uni} | {first('live')} | {first('proposed')} |")
        lk = (rep.get("lookalikes") or {}).get("quarterly_inflection")
        if lk and lk.get("flagged_priced", {}).get("n"):
            a = lk["flagged_priced"]
            lk_rows.append(f"| quarterly_inflection | {it['id']} | {lk['date']} | {a['n']} | "
                           f"{pct(a['12m']['median'])} | {pct(a['12m']['hit_rate'])} | {pct(a['12m']['beat_spy'])} | "
                           f"{pct((lk.get('spy') or {}).get('12m'))} | {lk['no_current_ticker']} |")
    for e in expectations():
        rep = load_json(CASES / str(e["case"]).upper() / "replay.json", None)
        got = ((rep or {}).get("summary", {}).get("signals", {}).get(e["signal"]) or {}).get("first")
        ok = got is not None and got <= str(e["by"])
        exp_rows.append(f"| {e['case']} | {e['signal']} | {e['by']} | {got or 'never'} | {'PASS' if ok else 'FAIL'} |")
    text = ["# Case scoreboard", "",
            f"Updated {dt.date.today().isoformat()}. Generated by `python -m bargain_hunter cases`; do not edit.", "",
            "## Cases", "",
            "A live signal means the nightly scan would have listed the stock as a candidate that day. "
            "Whether it became a research pack also depended on its rank among that night's candidates "
            "(about 200, of which 12 get packs).", "",
            "| Case | Status | Window low → peak | Enters universe | First live signal | First proposed signal |",
            "|---|---|---|---|---|---|", *rows, "",
            "## Rule precision (lookalikes on the case's fire day)", "",
            "The same rule applied to every SEC filer that day. Forward returns use current tickers only, so "
            "failures that delisted are missing (counted in the last column).", "",
            "| Rule | Case | Day | Flagged | 12m median | 12m hit rate | 12m beat SPY | SPY 12m | No ticker |",
            "|---|---|---|---|---|---|---|---|---|", *(lk_rows or ["| | | | | | | | | |"]), "",
            "## Regression expectations (research/cases/expectations.yaml)", "",
            "| Case | Signal | Must fire by | First fired | Result |", "|---|---|---|---|---|",
            *(exp_rows or ["| | none yet | | | |"])]
    out = CASES / "SCOREBOARD.md"
    out.write_text("\n".join(text) + "\n", encoding="utf-8")
    return out


def listing() -> list[dict]:
    return [{"id": it["id"], "ticker": it["ticker"], "window": [it["start"], it["end"]], "status": status(it),
             "has_background": (CASES / it["id"] / "background.md").exists()} for it in load_inbox()]
