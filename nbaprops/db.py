"""Minimal Supabase (PostgREST) client: batched upserts and RPC calls with the service key.

Reads SUPABASE_URL / SUPABASE_SERVICE_KEY from the environment (.env locally, Actions secrets in the cloud).
"""
from __future__ import annotations

import json
import math
import os
import time

import pandas as pd
import requests

BATCH = 1000


def _cfg() -> tuple[str, dict]:
    try:
        from dotenv import load_dotenv
        load_dotenv(os.path.join(os.path.dirname(__file__), "..", ".env"))
    except ImportError:
        pass
    # strip: pasted secrets often carry a trailing newline, which requests rejects in a header
    url, key = os.environ["SUPABASE_URL"].strip().rstrip("/"), os.environ["SUPABASE_SERVICE_KEY"].strip()
    return url, {"apikey": key, "Authorization": f"Bearer {key}", "Content-Type": "application/json"}


def records(df: pd.DataFrame) -> list[dict]:
    """JSON-safe rows: NaN -> null, whole-number floats -> int, timestamps -> ISO strings."""
    df = df.copy()
    for c in df.columns:
        s = df[c]
        if pd.api.types.is_float_dtype(s) and ((s.dropna() % 1) == 0).all():
            df[c] = s.astype("Int64")
        elif pd.api.types.is_datetime64_any_dtype(s):
            df[c] = s.map(lambda t: t.isoformat() if pd.notna(t) else None)
    out = json.loads(df.to_json(orient="records", date_format="iso"))
    for r in out:
        for k, v in r.items():
            if isinstance(v, float) and math.isnan(v):
                r[k] = None
    return out


def upsert(table: str, df: pd.DataFrame, on_conflict: str, session: requests.Session | None = None) -> int:
    url, h = _cfg()
    s = session or requests.Session()
    h = {**h, "Prefer": "resolution=merge-duplicates,return=minimal"}
    rows = records(df)
    for i in range(0, len(rows), BATCH):
        r = s.post(f"{url}/rest/v1/{table}", params={"on_conflict": on_conflict}, headers=h,
                   data=json.dumps(rows[i:i + BATCH]), timeout=120)
        if r.status_code >= 300:
            raise RuntimeError(f"upsert {table} rows {i}-{i + BATCH}: {r.status_code} {r.text[:500]}")
    return len(rows)


def insert_ignore(table: str, df: pd.DataFrame, on_conflict: str, session: requests.Session | None = None) -> int:
    """Insert rows; rows whose key already exists are skipped (never overwritten)."""
    url, h = _cfg()
    s = session or requests.Session()
    h = {**h, "Prefer": "resolution=ignore-duplicates,return=minimal"}
    rows = records(df)
    for i in range(0, len(rows), BATCH):
        r = s.post(f"{url}/rest/v1/{table}", params={"on_conflict": on_conflict}, headers=h,
                   data=json.dumps(rows[i:i + BATCH]), timeout=120)
        if r.status_code >= 300:
            raise RuntimeError(f"insert {table} rows {i}-{i + BATCH}: {r.status_code} {r.text[:500]}")
    return len(rows)


def delete(table: str, filters: dict[str, str]) -> int:
    """DELETE rows matching PostgREST filters; returns the number deleted."""
    if not filters:
        raise ValueError("refusing to delete without filters")
    url, h = _cfg()
    r = requests.delete(f"{url}/rest/v1/{table}", params=filters,
                        headers={**h, "Prefer": "count=exact,return=minimal"}, timeout=300)
    if r.status_code >= 300:
        raise RuntimeError(f"delete {table}: {r.status_code} {r.text[:500]}")
    return int(r.headers.get("Content-Range", "*/0").split("/")[-1])


def update(table: str, filters: dict[str, str], fields: dict) -> None:
    """PATCH the rows matching PostgREST filters with `fields`."""
    if not filters:
        raise ValueError("refusing to update without filters")
    url, h = _cfg()
    r = requests.patch(f"{url}/rest/v1/{table}", params=filters, data=json.dumps(fields, default=str),
                       headers={**h, "Prefer": "return=minimal"}, timeout=120)
    if r.status_code >= 300:
        raise RuntimeError(f"update {table}: {r.status_code} {r.text[:500]}")


def storage_put(bucket: str, path: str, data: bytes, content_type: str = "application/octet-stream") -> None:
    url, h = _cfg()
    r = requests.post(f"{url}/storage/v1/object/{bucket}/{path}", data=data, timeout=300,
                      headers={"apikey": h["apikey"], "Authorization": h["Authorization"],
                               "Content-Type": content_type, "x-upsert": "true"})
    if r.status_code >= 300:
        raise RuntimeError(f"storage put {bucket}/{path}: {r.status_code} {r.text[:300]}")


def storage_delete(bucket: str, path: str) -> None:
    url, h = _cfg()
    r = requests.delete(f"{url}/storage/v1/object/{bucket}", json={"prefixes": [path]}, timeout=120,
                        headers={"apikey": h["apikey"], "Authorization": h["Authorization"]})
    if r.status_code >= 300:
        raise RuntimeError(f"storage delete {bucket}/{path}: {r.status_code} {r.text[:300]}")


def storage_list(bucket: str, prefix: str) -> list[str]:
    """Object names directly under `prefix` (a folder, e.g. 'music'), sorted; folders and placeholders skipped."""
    url, h = _cfg()
    r = requests.post(f"{url}/storage/v1/object/list/{bucket}", timeout=60, headers=h,
                      json={"prefix": prefix.strip("/") + "/", "limit": 1000, "sortBy": {"column": "name", "order": "asc"}})
    if r.status_code >= 300:
        raise RuntimeError(f"storage list {bucket}/{prefix}: {r.status_code} {r.text[:300]}")
    return sorted(o["name"] for o in r.json() if o.get("id") and not o["name"].startswith("."))


def storage_get(bucket: str, path: str) -> bytes | None:
    """Object bytes, or None if it does not exist."""
    url, h = _cfg()
    r = requests.get(f"{url}/storage/v1/object/{bucket}/{path}", timeout=300,
                     headers={"apikey": h["apikey"], "Authorization": h["Authorization"]})
    if r.status_code in (400, 404):
        return None
    if r.status_code >= 300:
        raise RuntimeError(f"storage get {bucket}/{path}: {r.status_code} {r.text[:300]}")
    return r.content


def rpc(fn: str, **args):
    url, h = _cfg()
    r = requests.post(f"{url}/rest/v1/rpc/{fn}", headers=h, data=json.dumps(args), timeout=60)
    r.raise_for_status()
    return r.json()


def count(table: str, _raw: dict[str, str] | None = None, **filters) -> int:
    url, h = _cfg()
    params = {"select": "*", **{k: f"eq.{v}" for k, v in filters.items()}, **(_raw or {})}
    r = requests.head(f"{url}/rest/v1/{table}", headers={**h, "Prefer": "count=exact", "Range": "0-0"},
                      params=params, timeout=60)
    r.raise_for_status()
    return int(r.headers["Content-Range"].split("/")[-1])


def select(table: str, columns: str = "*", filters: dict[str, str] | None = None, order: str | None = None,
           page: int = BATCH, workers: int = 8) -> pd.DataFrame:
    """All rows of a table/filter as a DataFrame, paged by Range header (PostgREST max rows = 1000).

    filters are raw PostgREST operators, e.g. {"game_date": "gte.2025-10-01", "game_id": "in.(1,2)"}.
    """
    from concurrent.futures import ThreadPoolExecutor

    url, h = _cfg()
    params = {"select": columns, **(filters or {})}
    if order:
        params["order"] = order
    total = count(table, _raw=filters or {})
    if total == 0:
        return pd.DataFrame()

    def get(start: int) -> list[dict]:
        hh = {**h, "Range-Unit": "items", "Range": f"{start}-{start + page - 1}"}
        for attempt in range(4):
            try:
                r = requests.get(f"{url}/rest/v1/{table}", headers=hh, params=params, timeout=120)
            except requests.RequestException:      # dropped connection / SSL EOF under load (seen 2026-11-03)
                if attempt == 3:
                    raise
                time.sleep(2 ** attempt)
                continue
            if r.status_code < 300:
                return r.json()
            if attempt == 3:
                r.raise_for_status()
        return []

    with ThreadPoolExecutor(workers) as ex:
        chunks = list(ex.map(get, range(0, total, page)))
    return pd.DataFrame([row for c in chunks for row in c])


def exists(table: str) -> bool:
    url, h = _cfg()
    r = requests.head(f"{url}/rest/v1/{table}", headers={**h, "Range": "0-0"}, params={"select": "*"}, timeout=60)
    return r.status_code < 300
