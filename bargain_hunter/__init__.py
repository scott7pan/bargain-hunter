"""Bargain Hunter: nightly scanner for mispriced US instruments.

Pipeline: screens (GitHub Actions) -> research packs -> Claude research task
-> verdicts -> Telegram alerts -> performance tracking.
"""

__version__ = "0.1.0"
