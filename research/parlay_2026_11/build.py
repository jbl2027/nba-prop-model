"""Parlay / promotions research dataset (2026-11-20, user).
games 2026-10-21 .. 2026-11-19 (regular season): closing main lines (prop_closing_lines), box scores (player_games),
and our v2 flagged picks (v_edge_results_props, scope best, is_final) 11/8 .. 11/19. Writes parquet here (gitignored)."""
import sys, datetime as dt
from pathlib import Path
import pandas as pd
ROOT = Path(r"C:/Users/lasal/Projects/nba-prop-model"); sys.path.insert(0, str(ROOT))
from dotenv import load_dotenv; load_dotenv(ROOT / ".env")
from nbaprops import db
OUT = Path(__file__).parent
A, B = "2026-10-21", "2026-11-19"

g = db.select("games", "*", {"game_date": f"gte.{A}"})
g = g[(g.game_date <= B)]
if "season_type" in g.columns: g = g[g.season_type != "preseason"]
g["game_id"] = g.game_id.astype(str)
ids = sorted(g.game_id.unique()); print("games", len(ids), list(g.columns)[:15])
ch = lambda xs, n: [xs[i:i + n] for i in range(0, len(xs), n)]
L = pd.concat([db.select("prop_closing_lines", "game_id,book,market,player_key,player_name,line,over_price,under_price,suspended,game_date",
               {"game_id": f"in.({','.join(c)})", "player_key": "not.is.null"}) for c in ch(ids, 10)], ignore_index=True)
G = pd.concat([db.select("player_games", "game_id,nba_player_id,espn_player_id,player_name,team,min,did_not_play,dq_flag,pts,oreb,dreb,ast,fg3m,stl,blk,tov",
               {"game_id": f"in.({','.join(c)})"}) for c in ch(ids, 20)], ignore_index=True)
P = db.select("v_edge_results_props", "*", {"game_date": "gte.2026-11-08", "scope": "eq.best", "is_final": "is.true"})
P = P[P.game_date <= B]
for x in (L, G, P): x["game_id"] = x.game_id.astype(str)
print("closing lines", len(L), "box rows", len(G), "picks", len(P))
g.to_parquet(OUT / "games.parquet"); L.to_parquet(OUT / "closing.parquet"); G.to_parquet(OUT / "box.parquet"); P.to_parquet(OUT / "picks.parquet")
