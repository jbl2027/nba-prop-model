"""Research dataset 2026-10-25 .. 2026-11-17 (morning run): projections (+ sim inputs), dists, actuals, all prop lines.
Replays (data/season_replay/D) before 11/8, live Supabase rows from 11/8. Writes parquet to this folder."""
import sys, json, datetime as dt
from pathlib import Path
import numpy as np, pandas as pd
ROOT = Path(r"C:/Users/lasal/Projects/nba-prop-model"); sys.path.insert(0, str(ROOT))
from dotenv import load_dotenv; load_dotenv(ROOT / ".env")
from nbaprops import db
OUT = Path(__file__).parent
START, LIVE, END = dt.date(2026, 10, 25), dt.date(2026, 11, 8), dt.date(2026, 11, 17)

def days(a, b): return [a + dt.timedelta(i) for i in range((b - a).days + 1)]

# --- projections + dists
P, D = [], []
for d in days(START, LIVE - dt.timedelta(1)):
    f = ROOT / "data/season_replay/D" / str(d)
    if (f / "projections.parquet").exists():
        p = pd.read_parquet(f / "projections.parquet"); p = p[p["mode"] == "morning"]; P.append(p.assign(src="replay"))
        D.append(pd.read_parquet(f / "projection_dists.parquet"))
lp = db.select("projections", "*", {"game_date": f"gte.{LIVE}", "run_kind": "eq.live", "mode": "eq.morning"})
lp = lp[pd.to_datetime(lp.game_date).dt.date <= END]
for c in ("asof_utc", "tip_utc"): lp[c] = pd.to_datetime(lp[c], utc=True, format="ISO8601")
lp = lp[lp.asof_utc < lp.tip_utc].sort_values("asof_utc").groupby(["game_id", "player_key"]).tail(1)
P.append(lp.assign(src="live"))
for r in lp.run_id.unique():
    D.append(db.select("projection_dists", "run_id,game_id,player_key,q,mean_x10,sf_lo,sf_n,sf_off,sf,m6_x10,recal", {"run_id": f"eq.{r}"}))
P = pd.concat(P, ignore_index=True)
for c in ("asof_utc", "tip_utc"): P[c] = pd.to_datetime(P[c], utc=True, format="ISO8601")
P["game_id"] = P.game_id.astype(str); P["game_date"] = pd.to_datetime(P.game_date).dt.date.astype(str)
D = pd.concat(D, ignore_index=True); D["game_id"] = D.game_id.astype(str)
for c in ("q", "mean_x10", "sf_lo", "sf_n", "sf_off", "sf", "m6_x10"):
    D[c] = D[c].apply(lambda v: json.loads(v) if isinstance(v, str) else list(v))
print("proj", len(P), P.groupby("src").size().to_dict(), "dists", len(D))
gids = sorted(P.game_id.unique())
# --- actuals
G = pd.concat([db.select("player_games", "game_id,nba_player_id,espn_player_id,min,did_not_play,dq_flag,pts,oreb,dreb,ast,fg3m,fg2a,fg3a,fta,fg2m,ftm,stl,blk,tov",
               {"game_id": f"in.({','.join(gids[i:i+20])})"}) for i in range(0, len(gids), 20)], ignore_index=True)
G["game_id"] = G.game_id.astype(str)
G["k1"] = G.nba_player_id.astype("Int64").astype(str); G["k2"] = "e:" + G.espn_player_id.astype(str)
G = pd.concat([G.assign(player_key=G.k1), G.assign(player_key=G.k2)]).drop_duplicates(["game_id", "player_key"]).drop(columns=["k1", "k2"])
# --- lines (all rows)
L = pd.concat([db.select("prop_lines", "game_id,book,market,player_key,line,over_price,under_price,suspended,is_closing,fetched_at",
               {"game_id": f"in.({','.join(gids[i:i+5])})", "player_key": "not.is.null"}) for i in range(0, len(gids), 5)], ignore_index=True)
L["game_id"] = L.game_id.astype(str); L["fetched_at"] = pd.to_datetime(L.fetched_at, utc=True, format="ISO8601")
print("actual rows", len(G), "line rows", len(L))
P.to_parquet(OUT / "proj.parquet"); D.to_parquet(OUT / "dists.parquet"); G.to_parquet(OUT / "actual.parquet"); L.to_parquet(OUT / "lines.parquet")
