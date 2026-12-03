"""Test setup: an isolated BH_ROOT (state, queue, ledger) per test session, plus
a fake HTTP layer that serves a small synthetic market so the whole nightly
pipeline can run offline."""
from __future__ import annotations

import os
import shutil
import sys
import tempfile
from pathlib import Path

REPO = Path(__file__).resolve().parent.parent
_ROOT = Path(tempfile.mkdtemp(prefix="bh-test-"))
os.environ["BH_ROOT"] = str(_ROOT)
shutil.copy(REPO / "config.yaml", _ROOT / "config.yaml")
(_ROOT / "research").mkdir()
shutil.copy(REPO / "research" / "holdco.yaml", _ROOT / "research" / "holdco.yaml")
shutil.copy(REPO / "research" / "watchlist.yaml", _ROOT / "research" / "watchlist.yaml")
shutil.copy(REPO / "research" / "themes.yaml", _ROOT / "research" / "themes.yaml")
sys.path.insert(0, str(REPO))

import pytest  # noqa: E402


@pytest.fixture(scope="session")
def root() -> Path:
    return _ROOT
