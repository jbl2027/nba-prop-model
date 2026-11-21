"""Every PrizePicks offer at morning flag time 11/8-11/19 with the v2 numbers (edge_calc, the live SQL): v2_fair = sportsbook
consensus moved to PrizePicks' line with the sim shape; v2_pe = edge-tier probability (model + market). Per game queries."""
import os, sys, requests
from pathlib import Path
import pandas as pd
ROOT = Path(r"C:/Users/lasal/Projects/nba-prop-model")
from dotenv import load_dotenv; load_dotenv(ROOT / ".env")
HERE = Path(__file__).parent
u, k = os.environ["SUPABASE_URL"], os.environ["SUPABASE_SERVICE_KEY"]; h = {"apikey": k, "Authorization": f"Bearer {k}"}
g = pd.read_parquet(HERE / "games.parquet"); g = g[(g.game_date >= "2026-11-08") & (g.game_date <= "2026-11-19")]
cols = "purpose,run_id,mode,game_id,game_date,tip_utc,team,opp,player_key,player_name,p_play,confidence,injury_status,market,line,fetched_at,v2_sc,v2_fair,v2_pe,v2_side,v2_ev,v2_flag,v2_elig,p_push"
out = []
for gid in sorted(g.game_id):
    r = requests.get(f"{u}/rest/v1/edge_calc", headers=h, params={"game_id": f"eq.{gid}", "book": "eq.prizepicks", "mode": "eq.morning", "select": cols}, timeout=60)
    r.raise_for_status(); out += r.json()
    print(gid, len(r.json()), end=" | ", flush=True)
X = pd.DataFrame(out); print("\nrows", len(X), X.purpose.value_counts().to_dict())
X.to_parquet(HERE / "pp_offers.parquet")
