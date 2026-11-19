"""Alt 3PM research dataset 2026-10-30 .. 2026-11-18 (morning run). Per player-game: morning projection + stored fg3m
survival (projection_dists), main-line 3PM offers (prop_lines, morning as-of and closing), every 3PM alt rung offer
(prop_alt_lines + the Storage archive of price-only ticks), actual threes. Writes parquet caches here (gitignored)."""
import sys, io, json, datetime as dt
from pathlib import Path
import numpy as np, pandas as pd
ROOT = Path(r"C:/Users/lasal/Projects/nba-prop-model"); sys.path.insert(0, str(ROOT))
from dotenv import load_dotenv; load_dotenv(ROOT / ".env")
from nbaprops import db
OUT = Path(__file__).parent
START, LIVE, END = dt.date(2026, 10, 30), dt.date(2026, 11, 8), dt.date(2026, 11, 18)
SI = 4  # fg3m in simulate.STATS
PCOLS = ["run_id", "game_id", "player_key", "player_name", "team", "opp", "game_date", "asof_utc", "tip_utc", "p_play",
         "confidence", "proj_min", "proj_fg3a", "proj_fg3m", "is_home", "spread_home", "total"]

def days(a, b): return [a + dt.timedelta(i) for i in range((b - a).days + 1)]

P, D = [], []
for d in days(START, LIVE - dt.timedelta(1)):
    f = ROOT / "data/season_replay/D" / str(d)
    if (f / "projections.parquet").exists():
        p = pd.read_parquet(f / "projections.parquet"); p = p[p["mode"] == "morning"]
        P.append(p[[c for c in PCOLS if c in p.columns]].assign(src="replay"))
        D.append(pd.read_parquet(f / "projection_dists.parquet")[["run_id", "game_id", "player_key", "sf_lo", "sf_n", "sf_off", "sf"]])
lp = db.select("projections", ",".join(PCOLS), {"game_date": f"gte.{LIVE}", "run_kind": "eq.live", "mode": "eq.morning"})
lp = lp[pd.to_datetime(lp.game_date).dt.date <= END]
for c in ("asof_utc", "tip_utc"): lp[c] = pd.to_datetime(lp[c], utc=True, format="ISO8601")
lp = lp[lp.asof_utc < lp.tip_utc].sort_values("asof_utc").groupby(["game_id", "player_key"]).tail(1)
P.append(lp.assign(src="live"))
for r in lp.run_id.unique():
    D.append(db.select("projection_dists", "run_id,game_id,player_key,sf_lo,sf_n,sf_off,sf", {"run_id": f"eq.{r}"}))
P = pd.concat(P, ignore_index=True)
for c in ("asof_utc", "tip_utc"): P[c] = pd.to_datetime(P[c], utc=True, format="ISO8601")
P["game_id"] = P.game_id.astype(str); P["game_date"] = pd.to_datetime(P.game_date).dt.date.astype(str)
D = pd.concat(D, ignore_index=True); D["game_id"] = D.game_id.astype(str)
for c in ("sf_lo", "sf_n", "sf_off", "sf"):
    D[c] = D[c].apply(lambda v: json.loads(v) if isinstance(v, str) else list(v))
P = P.merge(D, on=["run_id", "game_id", "player_key"])
# fg3m survival vector S[k] = P(X >= k), k = 0..15
def surv(r):
    lo, n, off = int(r.sf_lo[SI]), int(r.sf_n[SI]), int(r.sf_off[SI])
    return [1.0 if k < lo else (0.0 if k >= lo + n else r.sf[off + k - lo] / 10000.0) for k in range(16)]
P["S"] = [surv(r) for r in P.itertuples()]
P = P.drop(columns=["sf_lo", "sf_n", "sf_off", "sf"])
print("proj", len(P), P.groupby("src").size().to_dict())
gids = sorted(P.game_id.unique())

G = pd.concat([db.select("player_games", "game_id,nba_player_id,espn_player_id,min,did_not_play,dq_flag,fg3m,fg3a",
               {"game_id": f"in.({','.join(gids[i:i+20])})"}) for i in range(0, len(gids), 20)], ignore_index=True)
G["game_id"] = G.game_id.astype(str)
G["k1"] = G.nba_player_id.astype("Int64").astype(str); G["k2"] = "e:" + G.espn_player_id.astype(str)
G = pd.concat([G.assign(player_key=G.k1), G.assign(player_key=G.k2)]).drop_duplicates(["game_id", "player_key"]).drop(columns=["k1", "k2"])

L = pd.concat([db.select("prop_lines", "game_id,book,player_key,line,over_price,under_price,suspended,is_closing,fetched_at",
               {"game_id": f"in.({','.join(gids[i:i+10])})", "market": "eq.fg3m", "player_key": "not.is.null"})
               for i in range(0, len(gids), 10)], ignore_index=True)
L["game_id"] = L.game_id.astype(str); L["fetched_at"] = pd.to_datetime(L.fetched_at, utc=True, format="ISO8601")

A = pd.concat([db.select("prop_alt_lines", "game_id,book,kind,variant,player_key,line,over_price,under_price,suspended,is_closing,fetched_at",
               {"game_id": f"in.({','.join(gids[i:i+5])})", "market": "eq.fg3m", "player_key": "not.is.null"})
               for i in range(0, len(gids), 5)], ignore_index=True)
A["src_tbl"] = "live"
# archived price-only ticks (weekly prune) for the early weeks
names = db.storage_list("archive", "prop_alt_lines_archive")
arch = []
for nm in names:
    b = db.storage_get("archive", f"prop_alt_lines_archive/{nm}")
    if b:
        x = pd.read_parquet(io.BytesIO(b))
        x = x[(x.market == "fg3m") & x.game_id.astype(str).isin(set(gids)) & x.player_key.notna()]
        arch.append(x[[c for c in A.columns if c in x.columns and c != "src_tbl"]].assign(src_tbl="archive"))
print("archive files", names, "fg3m rows", sum(len(x) for x in arch))
A = pd.concat([A, *arch], ignore_index=True)
A["game_id"] = A.game_id.astype(str); A["fetched_at"] = pd.to_datetime(A.fetched_at, utc=True, format="ISO8601")
A["variant"] = A.variant.fillna("")
A = A.drop_duplicates(["game_id", "book", "kind", "variant", "player_key", "line", "fetched_at"])
print("actual", len(G), "main lines", len(L), "alt rows", len(A))
P.to_parquet(OUT / "proj.parquet"); G.to_parquet(OUT / "actual.parquet"); L.to_parquet(OUT / "lines.parquet"); A.to_parquet(OUT / "alts.parquet")
