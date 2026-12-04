"""Turn research verdicts into Telegram alerts.

* instant: a verdict that clears the thresholds in config.alerts.instant,
  sent as soon as it is pushed, with its memo attached;
* digest: once per research day (after _done.json), the top N verdicts plus
  a combined memo file;
* watchdog: if the research task did not finish by alerts.watchdog_hour_utc,
  a quant-only digest straight from the screens.
"""
from __future__ import annotations

import csv
import datetime as dt
from pathlib import Path

from ..config import Config
from ..util import LEDGER, QUEUE, ROOT, VERDICTS, dump_json, load_json, log, pct
from .telegram import Telegram, esc

VERDICT_RANK = {"BARGAIN": 2, "WATCH": 1, "PASS": 0}
ICON = {"BARGAIN": "🟢", "WATCH": "🟡", "PASS": "⚪"}
LEDGER_FIELDS = ["date", "id", "ticker", "module", "subtype", "verdict", "conviction", "spot",
                 "fair_value", "upside_pct", "structure", "structure_note", "expected_return", "kind"]


def normalise(v: dict) -> dict:
    """Verdict discipline (review of 4 Dec 2026): conviction 2 or below is a PASS, and a WATCH must
    name what would make it actionable. The research's own label is kept in `verdict_raw`."""
    raw = v.get("verdict")
    if raw in ("WATCH", "BARGAIN") and (v.get("conviction") or 0) <= 2:
        v["verdict_raw"], v["verdict"], v["downgrade"] = raw, "PASS", "conviction 2 or below"
    elif raw == "WATCH" and not str(v.get("watch_trigger") or "").strip():
        v["verdict_raw"], v["verdict"], v["downgrade"] = raw, "PASS", "WATCH without a trigger"
    return v


def load_verdicts(day_dir: Path) -> list[dict]:
    out = []
    for p in sorted(day_dir.glob("*.json")):
        if p.name.startswith("_"):
            continue
        v = load_json(p)
        if isinstance(v, dict) and v.get("verdict") in VERDICT_RANK:
            v.setdefault("slug", p.stem)
            v.setdefault("date", day_dir.name)
            out.append(normalise(v))
    return out


def _g(v: dict, *path, default=None):
    for k in path:
        v = v.get(k) if isinstance(v, dict) else None
    return default if v is None else v


def alert_score(v: dict) -> float:
    er = _g(v, "best_structure", "expected_return", default=0) or 0
    return VERDICT_RANK.get(v.get("verdict"), 0) * 10 + (v.get("conviction") or 0) + min(max(er, -1), 2)


def is_instant(v: dict, cfg: Config) -> bool:
    th = cfg.get_path("alerts.instant", {})
    asym = _g(v, "fair_value", "asymmetry", default=0)
    asym = float("inf") if asym is None and _g(v, "fair_value", "prob_below_spot") == 0 else (asym or 0)
    hard = bool(v.get("hard_fv"))
    return (v.get("verdict") == "BARGAIN"
            and (v.get("conviction") or 0) >= int(th.get("min_conviction", 4))
            and (asym >= float(th.get("min_asymmetry", 3.0)) or hard)
            and (_g(v, "best_structure", "expected_return", default=0) or 0) >= float(th.get("min_edge", 0.25)))


def _structure_line(v: dict) -> str:
    b = v.get("best_structure") or {}
    if not b:
        return ""
    risk = "undefined risk" if b.get("undefined_risk") else (
        f"max loss {pct(-b['max_loss_return'])} of capital" if b.get("max_loss_return") is not None else "")
    return (f"Best: {esc(b.get('note') or b.get('structure', ''))} — E[ret] {pct(b.get('expected_return'))}"
            f" ({pct(b.get('annualized_return'))}/yr), P(loss) {pct(b.get('prob_loss'))}"
            + (f", {risk}" if risk else ""))


def format_instant(v: dict) -> str:
    fv = v.get("fair_value") or {}
    tick = ", ".join(v.get("tickers", []))
    asym = fv.get("asymmetry")
    asym_txt = "∞" if asym is None and fv.get("prob_below_spot") == 0 else (f"{asym:.1f}x" if asym else "n/a")
    lines = [f"🚨 <b>{v['verdict']}</b> (needs your review) · <b>{esc(tick)}</b> — {esc(v.get('name', ''))}",
             f"<i>{esc(v.get('one_liner', ''))}</i>",
             f"Price ${v.get('spot') or 0:,.2f} → fair value ${fv.get('expected_value') or 0:,.2f} "
             f"({pct(fv.get('upside_pct'))}) · asymmetry {asym_txt} · "
             f"conviction {v.get('conviction')}/5",
             _structure_line(v)]
    for label, key in (("Catalysts", "catalysts"), ("Risks", "key_risks"), ("Exit if", "kill_criteria")):
        items = v.get(key) or []
        if items:
            lines.append(f"<b>{label}:</b> " + esc("; ".join(items[:3])))
    if v.get("sizing_note"):
        lines.append(f"<b>Sizing:</b> {esc(v['sizing_note'])}")
    lines.append(f"<code>{esc(v.get('module', ''))}/{esc(v.get('subtype', ''))}</code>")
    return "\n".join(l for l in lines if l)


def format_digest(day: str, verdicts: list[dict], size: int, done_note: str = "") -> str:
    ranked = sorted(verdicts, key=alert_score, reverse=True)
    keep = [v for v in ranked if v["verdict"] != "PASS"][:size]
    passed = [v for v in ranked if v["verdict"] == "PASS"]
    lines = [f"📊 <b>Bargain Hunter — {day}</b> ({len(verdicts)} researched)"]
    if not keep:
        lines.append("Nothing cleared the bar today.")
    for i, v in enumerate(keep, 1):
        fv = v.get("fair_value") or {}
        b = v.get("best_structure") or {}
        label = "BARGAIN (needs your review)" if v["verdict"] == "BARGAIN" else v["verdict"]
        trigger = f"\n    Trigger: {esc(str(v['watch_trigger'])[:160])}" if v.get("watch_trigger") else ""
        lines.append(f"{i}. {ICON[v['verdict']]} <b>{esc(', '.join(v.get('tickers', [])))}</b> "
                     f"{label} {v.get('conviction')}/5 — {esc(v.get('one_liner', ''))}"
                     f"\n    FV {pct(fv.get('upside_pct'))} vs price · {esc(b.get('note') or b.get('structure', '-'))}"
                     f" · E[ret] {pct(b.get('expected_return'))}, P(loss) {pct(b.get('prob_loss'))}{trigger}")
    if passed:
        lines.append("⚪ Passed: " + esc(", ".join(", ".join(v.get("tickers", [])[:1]) for v in passed)))
        down = [v for v in passed if v.get("downgrade")]
        if down:
            lines.append("<i>Counted as PASS: " + esc(", ".join(
                f"{(v.get('tickers') or ['?'])[0]} ({v['downgrade']})" for v in down)) + "</i>")
    if done_note:
        lines.append(f"<i>{esc(done_note[:300])}</i>")
    return "\n".join(lines)


def _append_ledger(v: dict, kind: str) -> None:
    path = LEDGER / "alerts.csv"
    new = not path.exists()
    path.parent.mkdir(parents=True, exist_ok=True)
    fv = v.get("fair_value") or {}
    b = v.get("best_structure") or {}
    with open(path, "a", newline="") as fh:
        w = csv.DictWriter(fh, fieldnames=LEDGER_FIELDS)
        if new:
            w.writeheader()
        w.writerow({"date": v.get("date"), "id": v.get("id"), "ticker": (v.get("tickers") or [""])[0],
                    "module": v.get("module"), "subtype": v.get("subtype"), "verdict": v.get("verdict"),
                    "conviction": v.get("conviction"), "spot": v.get("spot"),
                    "fair_value": fv.get("expected_value"), "upside_pct": fv.get("upside_pct"),
                    "structure": b.get("structure"), "structure_note": b.get("note"),
                    "expected_return": b.get("expected_return"), "kind": kind})


def _memo_path(v: dict) -> Path | None:
    m = v.get("memo")
    p = ROOT / m if m else None
    return p if p and p.exists() else None


def send(cfg: Config, tg: Telegram, watchdog: bool = False, now: dt.datetime | None = None) -> dict:
    now = now or dt.datetime.now(dt.timezone.utc)
    sent = load_json(LEDGER / "sent.json", {"instant": [], "digest": [], "watchdog": []})
    stats = {"instant": 0, "digest": 0, "watchdog": 0}
    days = sorted([d for d in VERDICTS.glob("*") if d.is_dir()])[-7:]
    for d in days:
        vs = load_verdicts(d)
        for v in vs:
            key = f"{d.name}/{v['slug']}"
            if key in sent["instant"] or not is_instant(v, cfg):
                continue
            tg.message(format_instant(v))
            memo = _memo_path(v)
            if memo:
                tg.document(memo, f"Memo: {esc(', '.join(v.get('tickers', [])))}")
            sent["instant"].append(key)
            _append_ledger(v, "instant")
            stats["instant"] += 1
        done = load_json(d / "_done.json")
        if done and d.name not in sent["digest"]:
            tg.message(format_digest(d.name, vs, int(cfg.get_path("alerts.digest_size", 5)), done.get("notes", "")))
            combined = _combine_memos(d.name, vs)
            if combined:
                tg.document(combined, f"All memos {d.name}")
            logged = {k.split("/", 1)[1] for k in sent["instant"] if k.startswith(d.name)}
            for v in vs:
                if v["verdict"] != "PASS" and v["slug"] not in logged:
                    _append_ledger(v, "digest")
            sent["digest"].append(d.name)
            stats["digest"] += 1
    if watchdog:
        stats["watchdog"] = _watchdog(cfg, tg, sent, now)
    dump_json(sent, LEDGER / "sent.json")
    return stats


def _combine_memos(day: str, vs: list[dict]) -> Path | None:
    parts = []
    for v in sorted(vs, key=alert_score, reverse=True):
        m = _memo_path(v)
        if m:
            parts.append(m.read_text())
    if not parts:
        return None
    out = ROOT / "research" / "memos" / day / f"_digest-{day}.md"
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(f"# Bargain Hunter memos — {day}\n\n" + "\n\n---\n\n".join(parts))
    return out


def _watchdog(cfg: Config, tg: Telegram, sent: dict, now: dt.datetime) -> int:
    if now.hour < int(cfg.get_path("alerts.watchdog_hour_utc", 7)):
        return 0
    qdays = sorted(d for d in QUEUE.glob("*") if (d / "index.json").exists())
    if not qdays:
        return 0
    q = qdays[-1]
    if q.name in sent["watchdog"] or q.name in sent["digest"] or (VERDICTS / q.name / "_done.json").exists():
        return 0
    if (now.date() - dt.date.fromisoformat(q.name)).days > 4:
        return 0
    cands = (load_json(q / "candidates.json", {}) or {}).get("candidates", [])
    idx = (load_json(q / "index.json", {}) or {}).get("items", [])
    lines = [f"⚠️ <b>Research didn't finish for {q.name}</b> — quant-only shortlist (not researched):"]
    for i, c in enumerate(idx[: int(cfg.get_path("alerts.digest_size", 5))] or cands[:5], 1):
        lines.append(f"{i}. <b>{esc(', '.join(c.get('tickers', [])))}</b> [{esc(c.get('module'))}] "
                     f"{esc(c.get('headline', ''))}")
    tg.message("\n".join(lines))
    sent["watchdog"].append(q.name)
    return 1
