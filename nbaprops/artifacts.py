"""Versioned model artifacts in Supabase Storage (private bucket `models`, sql/006), or a local folder.

Layout:  models/<name>/<version>/<file>          one folder per trained version (immutable)
         models/<name>/champion.json             {"champion": v, "history": [v, older, oldest]}  (last 3)
publish() uploads a version and makes it champion; rollback() moves the pointer back; load() returns the
champion's files (or a given version) as bytes. Live runs load the champion once per run.
"""
from __future__ import annotations

import datetime as dt
import json
from pathlib import Path

from nbaprops import db

BUCKET = "models"
KEEP = 3


class SupabaseArtifacts:
    def put(self, path: str, data: bytes) -> None:
        db.storage_put(BUCKET, path, data)

    def get(self, path: str) -> bytes | None:
        return db.storage_get(BUCKET, path)


class LocalArtifacts:
    def __init__(self, root: Path):
        self.root = Path(root)

    def put(self, path: str, data: bytes) -> None:
        p = self.root / path
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_bytes(data)

    def get(self, path: str) -> bytes | None:
        p = self.root / path
        return p.read_bytes() if p.exists() else None


def pointer(store, name: str) -> dict:
    raw = store.get(f"{name}/champion.json")
    return json.loads(raw) if raw else {"champion": None, "history": []}


def publish(store, name: str, files: dict[str, bytes], meta: dict, version: str | None = None) -> str:
    version = version or dt.datetime.now(dt.timezone.utc).strftime("%Y%m%dT%H%M%SZ")
    for f, data in files.items():
        store.put(f"{name}/{version}/{f}", data)
    store.put(f"{name}/{version}/meta.json", json.dumps({**meta, "version": version}, indent=1).encode())
    p = pointer(store, name)
    hist = [version] + [v for v in p["history"] if v != version]
    store.put(f"{name}/champion.json", json.dumps({"champion": version, "history": hist[:KEEP],
                                                  "updated_utc": dt.datetime.now(dt.timezone.utc).isoformat()}).encode())
    return version


def rollback(store, name: str) -> str:
    p = pointer(store, name)
    if len(p["history"]) < 2:
        raise RuntimeError(f"no earlier {name} version to roll back to")
    hist = p["history"][1:] + p["history"][:1]
    store.put(f"{name}/champion.json", json.dumps({"champion": hist[0], "history": hist,
                                                  "updated_utc": dt.datetime.now(dt.timezone.utc).isoformat()}).encode())
    return hist[0]


def load(store, name: str, files: list[str], version: str | None = None) -> tuple[dict[str, bytes], dict]:
    version = version or pointer(store, name)["champion"]
    if not version:
        raise RuntimeError(f"no published {name} model")
    meta = json.loads(store.get(f"{name}/{version}/meta.json") or b"{}")
    out = {f: store.get(f"{name}/{version}/{f}") for f in files}
    missing = [f for f, b in out.items() if b is None]
    if missing:
        raise RuntimeError(f"{name} {version}: missing {missing}")
    return out, meta
