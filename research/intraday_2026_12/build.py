"""Phase 0 data: 2026-11-08..12-04 live projections (all modes) + dists, every prop_lines row, box scores, v2 params."""
import sys, json
from pathlib import Path
import pandas as pd
from dotenv import load_dotenv; load_dotenv(".env")
from nbaprops import db
OUT = Path(sys.argv[1]); OUT.mkdir(exist_ok=True)
A, B = "2026-11-08", "2026-12-04"

P = db.select("projections", "run_id,mode,run_kind,asof_utc,tip_utc,game_id,game_date,player_key,player_name,team,p_play,confidence,injury_status",
              {"game_date": f"gte.{A}", "run_kind": "eq.live"})
P = P[P.game_date <= B].copy()
for c in ("asof_utc", "tip_utc"): P[c] = pd.to_datetime(P[c], utc=True, format="ISO8601")
P = P[P.asof_utc < P.tip_utc]
P["game_id"] = P.game_id.astype(str)
print("projections", len(P), P["mode"].value_counts().to_dict(), "runs", P.run_id.nunique())
P.to_parquet(OUT / "proj.parquet")

D = []
for r in sorted(P.run_id.unique()):
    D.append(db.select("projection_dists", "run_id,game_id,player_key,sf_lo,sf_n,sf_off,sf", {"run_id": f"eq.{r}"}))
D = pd.concat(D, ignore_index=True); D["game_id"] = D.game_id.astype(str)
for c in ("sf_lo", "sf_n", "sf_off", "sf"):
    D[c] = D[c].apply(lambda v: json.loads(v) if isinstance(v, str) else list(v))
print("dists", len(D)); D.to_parquet(OUT / "dists.parquet")

gids = sorted(P.game_id.unique())
L = pd.concat([db.select("prop_lines", "game_id,book,market,propline_player_id,player_key,line,over_price,under_price,suspended,is_closing,fetched_at",
               {"game_id": f"in.({','.join(gids[i:i+3])})"}) for i in range(0, len(gids), 3)], ignore_index=True)
L["game_id"] = L.game_id.astype(str); L["fetched_at"] = pd.to_datetime(L.fetched_at, utc=True, format="ISO8601")
print("lines", len(L)); L.to_parquet(OUT / "lines.parquet")

G = pd.concat([db.select("player_games", "game_id,nba_player_id,espn_player_id,min,did_not_play,dq_flag,pts,oreb,dreb,ast,fg3m",
               {"game_id": f"in.({','.join(gids[i:i+20])})"}) for i in range(0, len(gids), 20)], ignore_index=True)
G.to_parquet(OUT / "box.parquet"); print("box", len(G))

json.dump({"config": db.select("edge_rule_config", "*").to_dict("records"),
           "centers": db.select("edge_rule_centers", "*").to_dict("records")}, open(OUT / "params.json", "w"), default=str, indent=1)
print(open(OUT / "params.json").read())
