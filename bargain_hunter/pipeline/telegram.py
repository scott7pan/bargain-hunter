"""Minimal Telegram Bot API client (sendMessage, sendDocument)."""
from __future__ import annotations

import html
from pathlib import Path

import requests

from ..util import log

API = "https://api.telegram.org/bot{token}/{method}"
LIMIT = 4000


def esc(s: str) -> str:
    return html.escape(str(s), quote=False)


class Telegram:
    def __init__(self, token: str | None, chat_id: str | None, dry_run: bool = False):
        self.token, self.chat = token, chat_id
        self.dry = dry_run or not (token and chat_id)
        self.sent: list[dict] = []   # for tests / dry runs

    def _call(self, method: str, **kw) -> dict:
        if self.dry:
            self.sent.append({"method": method, **{k: v for k, v in kw.items() if k != "files"}})
            log.info("[dry-run telegram] %s %s", method, str(kw.get("data", ""))[:200])
            return {"ok": True}
        r = requests.post(API.format(token=self.token, method=method), timeout=60, **kw)
        j = r.json() if r.headers.get("content-type", "").startswith("application/json") else {}
        if not j.get("ok"):
            raise RuntimeError(f"telegram {method} failed: {r.status_code} {r.text[:200]}")
        return j

    def message(self, text: str) -> None:
        for chunk in split(text):
            self._call("sendMessage", data={"chat_id": self.chat, "text": chunk, "parse_mode": "HTML",
                                            "disable_web_page_preview": "true"})

    def document(self, path: Path, caption: str = "") -> None:
        if self.dry:
            self._call("sendDocument", data={"caption": caption, "file": str(path)})
            return
        with open(path, "rb") as fh:
            self._call("sendDocument", data={"chat_id": self.chat, "caption": caption[:1000],
                                             "parse_mode": "HTML"},
                       files={"document": (path.name, fh)})


def split(text: str, limit: int = LIMIT) -> list[str]:
    if len(text) <= limit:
        return [text]
    parts, cur = [], ""
    for line in text.split("\n"):
        if len(cur) + len(line) + 1 > limit:
            parts.append(cur)
            cur = ""
        cur += line + "\n"
    if cur:
        parts.append(cur)
    return parts
