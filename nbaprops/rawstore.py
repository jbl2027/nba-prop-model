"""Local immutable store for raw pulls (data/raw/, gitignored). Each file records its fetch timestamp."""
from __future__ import annotations

import datetime as dt
import gzip
import json
from pathlib import Path
from typing import Any, Callable

ROOT = Path(__file__).resolve().parents[1] / "data" / "raw"


def _path(source: str, key: str) -> Path:
    return ROOT / source / f"{key}.json.gz"


def load(source: str, key: str) -> dict | None:
    p = _path(source, key)
    if not p.exists():
        return None
    with gzip.open(p, "rt", encoding="utf-8") as f:
        return json.load(f)


def save(source: str, key: str, payload: Any) -> dict:
    p = _path(source, key)
    p.parent.mkdir(parents=True, exist_ok=True)
    if p.exists():  # never overwrite: keep the previous pull under its own fetch timestamp
        old_ts = load(source, key)["fetched_at_utc"].replace(":", "").replace("+0000", "Z")
        p.replace(p.with_name(f"{key}.{old_ts}.json.gz"))
    rec ={"fetched_at_utc": dt.datetime.now(dt.timezone.utc).isoformat(timespec="seconds"), "payload": payload}
    tmp = p.with_suffix(".tmp")
    with gzip.open(tmp, "wt", encoding="utf-8") as f:
        json.dump(rec, f)
    tmp.replace(p)
    return rec


def cached(source: str, key: str, fetch: Callable[[], Any], refresh: bool = False) -> Any:
    """Return the stored payload for (source, key), fetching and storing it once if absent."""
    rec = None if refresh else load(source, key)
    if rec is None:
        rec = save(source, key, fetch())
    return rec["payload"]
