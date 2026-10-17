"""Shared HTTP session: browser-like headers, per-host rate limiting, retries with backoff."""
from __future__ import annotations

import threading
import time
from urllib.parse import urlparse

import requests
from requests.adapters import HTTPAdapter
from urllib3.util.retry import Retry

CHROME_UA = (
    "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
    "(KHTML, like Gecko) Chrome/143.0.0.0 Safari/537.36"
)
BROWSER_HEADERS = {
    "User-Agent": CHROME_UA,
    "Accept": "application/json, text/plain, */*",
    "Accept-Language": "en-US,en;q=0.9",
    "Accept-Encoding": "gzip, deflate",
    "Origin": "https://www.nba.com",
    "Referer": "https://www.nba.com/",
    "sec-ch-ua": '"Google Chrome";v="143", "Chromium";v="143", "Not A(Brand";v="24"',
    "sec-ch-ua-mobile": "?0",
    "sec-ch-ua-platform": '"Windows"',
    "Sec-Fetch-Dest": "empty",
    "Sec-Fetch-Mode": "cors",
    "Sec-Fetch-Site": "same-site",
}

# Minimum seconds between requests to the same host. stats.nba.com is the strict one.
HOST_MIN_INTERVAL = {
    "stats.nba.com": 0.6,
    "ak-static.cms.nba.com": 0.2,
    "site.api.espn.com": 0.2,
    "sports.core.api.espn.com": 0.2,
}

_last_call: dict[str, float] = {}
_lock = threading.Lock()
_session: requests.Session | None = None


def _throttle(url: str) -> None:
    host = urlparse(url).netloc
    interval = HOST_MIN_INTERVAL.get(host, 0.0)
    if not interval:
        return
    with _lock:
        wait = _last_call.get(host, 0.0) + interval - time.monotonic()
        if wait > 0:
            time.sleep(wait)
        _last_call[host] = time.monotonic()


def make_session(retries: int = 3, backoff: float = 1.0) -> requests.Session:
    s = requests.Session()
    s.headers.update(BROWSER_HEADERS)
    retry = Retry(
        total=retries,
        backoff_factor=backoff,
        status_forcelist=(429, 500, 502, 503, 504),
        allowed_methods=("GET", "HEAD"),
        raise_on_status=False,
    )
    adapter = HTTPAdapter(max_retries=retry)
    s.mount("https://", adapter)
    s.mount("http://", adapter)
    return s


def session() -> requests.Session:
    global _session
    if _session is None:
        _session = make_session()
    return _session


def get(url: str, timeout: float = 20, **kw) -> requests.Response:
    _throttle(url)
    return session().get(url, timeout=timeout, **kw)


def head(url: str, timeout: float = 15, **kw) -> requests.Response:
    _throttle(url)
    return session().head(url, timeout=timeout, **kw)
