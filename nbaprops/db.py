"""Minimal Supabase (PostgREST) client: batched upserts and RPC calls with the service key.

Reads SUPABASE_URL / SUPABASE_SERVICE_KEY from the environment (.env locally, Actions secrets in the cloud).
"""
from __future__ import annotations

import json
import math
import os

import pandas as pd
import requests

BATCH = 1000


def _cfg() -> tuple[str, dict]:
    try:
        from dotenv import load_dotenv
        load_dotenv(os.path.join(os.path.dirname(__file__), "..", ".env"))
    except ImportError:
        pass
    url, key = os.environ["SUPABASE_URL"].rstrip("/"), os.environ["SUPABASE_SERVICE_KEY"]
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


def rpc(fn: str, **args):
    url, h = _cfg()
    r = requests.post(f"{url}/rest/v1/rpc/{fn}", headers=h, data=json.dumps(args), timeout=60)
    r.raise_for_status()
    return r.json()


def count(table: str, **filters) -> int:
    url, h = _cfg()
    params = {"select": "*", **{k: f"eq.{v}" for k, v in filters.items()}}
    r = requests.head(f"{url}/rest/v1/{table}", headers={**h, "Prefer": "count=exact", "Range": "0-0"},
                      params=params, timeout=60)
    r.raise_for_status()
    return int(r.headers["Content-Range"].split("/")[-1])
