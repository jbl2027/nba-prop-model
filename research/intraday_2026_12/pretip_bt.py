"""Proxy for 'intraday new edges': v2 flags at the pre-tip run (~5-6:30 PM ET, fresh lines + pre-tip projection)
that were NOT flagged in the morning, vs the morning record. Graded at the flag price (scope best), CLV vs close."""
import os, sys, requests, pandas as pd, numpy as np
from concurrent.futures import ThreadPoolExecutor
from dotenv import load_dotenv; load_dotenv(".env")
u, k = os.environ["SUPABASE_URL"], os.environ["SUPABASE_SERVICE_KEY"]; h = {"apikey": k, "Authorization": "Bearer " + k}
SP = sys.argv[1]
dates = [str(d.date()) for d in pd.date_range("2026-11-19", "2026-12-04")]
def get(d):
    r = requests.get(u + "/rest/v1/v_edge_results_props", headers=h, params={"game_date": f"eq.{d}", "scope": "eq.best", "edge_rule": "eq.v2"}, timeout=280)
    r.raise_for_status(); return r.json()
with ThreadPoolExecutor(3) as ex: rows = sum(ex.map(get, dates), [])
X = pd.DataFrame(rows); X.to_parquet(SP + "/vers.parquet")
print(X.version.value_counts().to_dict(), X.result.value_counts().to_dict())
