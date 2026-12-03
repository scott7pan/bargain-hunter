"""Configuration loading (config.yaml + environment secrets)."""
from __future__ import annotations

import os
from pathlib import Path
from typing import Any

import yaml

from .util import ROOT


class Config(dict):
    """dict with dotted lookup: cfg.get_path('modules.value.top_n', 30)."""

    def get_path(self, path: str, default: Any = None) -> Any:
        node: Any = self
        for part in path.split("."):
            if not isinstance(node, dict) or part not in node:
                return default
            node = node[part]
        return node

    def module(self, name: str) -> dict:
        return dict(self.get_path(f"modules.{name}", {}) or {})

    # Secrets / environment -------------------------------------------------
    @property
    def sec_user_agent(self) -> str:
        ua = os.environ.get("SEC_USER_AGENT", "").strip()
        # SEC requires "Name email"; a generic fallback keeps local tests running.
        return ua or "BargainHunter research bot admin@example.com"

    @property
    def massive_key(self) -> str | None:
        return os.environ.get("MASSIVE_API_KEY") or None

    @property
    def telegram_token(self) -> str | None:
        return os.environ.get("TELEGRAM_BOT_TOKEN") or None

    @property
    def telegram_chat(self) -> str | None:
        return os.environ.get("TELEGRAM_CHAT_ID") or None


def load_config(path: str | Path | None = None) -> Config:
    p = Path(path) if path else ROOT / "config.yaml"
    with open(p) as fh:
        return Config(yaml.safe_load(fh) or {})
