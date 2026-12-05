"""Polite HTTP client: per-host rate limits, retries with backoff, optional disk cache."""
from __future__ import annotations

import hashlib
import json
import threading
import time
from pathlib import Path
from typing import Any
from urllib.parse import urlparse

import requests

from ..util import STATE, log

BROWSER_UA = (
    "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) AppleWebKit/537.36 "
    "(KHTML, like Gecko) Chrome/131.0 Safari/537.36"
)

# Minimum seconds between requests per host (SEC asks for <= 10 req/s).
HOST_INTERVAL = {
    "sec.gov": 0.11,                  # www, data and efts share SEC's 10/s fair-access limit
    "cdn.cboe.com": 0.15,
    "api.massive.com": 12.5,          # free tier: 5 calls/minute
    "publicreporting.cftc.gov": 0.3,
    "api.elections.kalshi.com": 0.25,
    "www.cefconnect.com": 1.0,
    "substack.com": 1.0,
}


class HttpError(RuntimeError):
    pass


class Http:
    def __init__(self, user_agent: str, cache_dir: Path | None = None):
        self.s = requests.Session()
        self.s.headers.update({"User-Agent": user_agent, "Accept-Encoding": "gzip, deflate"})
        self.cache_dir = cache_dir or (STATE / "http_cache")
        self._last: dict[str, float] = {}
        self._lock = threading.Lock()

    def _throttle(self, host: str) -> None:
        # SEC's fair-access limit (10 requests a second) covers all of its hosts together
        if host.endswith("sec.gov"):
            host = "sec.gov"
        gap = HOST_INTERVAL.get(host, 0.2)
        with self._lock:
            wait = self._last.get(host, 0) + gap - time.monotonic()
            if wait > 0:
                time.sleep(wait)
            self._last[host] = time.monotonic()

    def _cache_path(self, url: str, params: dict | None) -> Path:
        key = hashlib.sha1((url + json.dumps(params or {}, sort_keys=True)).encode()).hexdigest()
        return self.cache_dir / key[:2] / f"{key}.body"

    def get(
        self,
        url: str,
        params: dict | None = None,
        *,
        ttl: float = 0,
        headers: dict | None = None,
        retries: int = 3,
        timeout: float = 30,
        allow_404: bool = False,
    ) -> bytes | None:
        """GET with retries. ttl>0 caches the body on disk for ttl seconds."""
        cp = self._cache_path(url, params) if ttl > 0 else None
        if cp and cp.exists() and time.time() - cp.stat().st_mtime < ttl:
            return cp.read_bytes()
        host = urlparse(url).netloc
        last_err: Exception | None = None
        for attempt in range(retries + 1):
            self._throttle(host)
            try:
                r = self.s.get(url, params=params, headers=headers, timeout=timeout)
            except requests.RequestException as e:
                last_err = e
            else:
                if r.status_code == 200:
                    if cp:
                        cp.parent.mkdir(parents=True, exist_ok=True)
                        cp.write_bytes(r.content)
                    return r.content
                if r.status_code == 404 and allow_404:
                    return None
                if r.status_code in (429, 500, 502, 503, 504):
                    last_err = HttpError(f"{r.status_code} {url}")
                else:
                    raise HttpError(f"{r.status_code} {url}: {r.text[:200]}")
            time.sleep(min(2 ** attempt * 1.5, 30))
        raise HttpError(f"giving up on {url}: {last_err}")

    def get_json(self, url: str, params: dict | None = None, **kw: Any) -> Any:
        body = self.get(url, params, **kw)
        if body is None:
            return None
        try:
            return json.loads(body)
        except json.JSONDecodeError as e:
            log.warning("non-JSON response from %s: %s", url, body[:120])
            raise HttpError(f"bad JSON from {url}") from e
