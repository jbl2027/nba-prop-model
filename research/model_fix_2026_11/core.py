"""Shared helpers for the research scripts."""
import sys, json
from pathlib import Path
import numpy as np, pandas as pd
ROOT = Path(r"C:/Users/lasal/Projects/nba-prop-model"); sys.path.insert(0, str(ROOT))
HERE = Path(__file__).parent  # parquet caches are written here (gitignored)
STATS = ["min", "pts", "reb", "ast", "fg3m", "stl", "blk", "tov", "pra", "pr", "pa", "ra"]
MK = ["pts", "reb", "ast", "fg3m", "pra", "pr", "pa", "ra"]
DFS = {"prizepicks", "underdog"}
pd.set_option("display.width", 250); pd.set_option("display.max_columns", 40)

def imp(p):
    p = np.asarray(p, float); return np.where(p < 0, -p / (100 - p), 100 / (p + 100))
def payout(p):
    p = np.asarray(p, float); return np.where(p > 0, p / 100, 100 / -p)

def load():
    P = pd.read_parquet(HERE / "proj.parquet"); D = pd.read_parquet(HERE / "dists.parquet")
    G = pd.read_parquet(HERE / "actual.parquet"); L = pd.read_parquet(HERE / "lines.parquet")
    G = G[~G.did_not_play.astype(bool) & (G["min"].fillna(0) > 0) & ~G.dq_flag.fillna(False).astype(bool)].copy()
    G["reb"] = G.oreb + G.dreb
    for k, cols in {"pra": ("pts", "reb", "ast"), "pr": ("pts", "reb"), "pa": ("pts", "ast"), "ra": ("reb", "ast")}.items():
        G[k] = sum(G[c] for c in cols)
    return P, D, G, L

def offers(P, L, at="asof"):
    """Each book's latest unsuspended, two-sided main line per prop at or before the morning as-of (or closing)."""
    a = P[["game_id", "player_key", "asof_utc", "tip_utc"]].drop_duplicates(["game_id", "player_key"])
    x = L[L.market.isin(MK)].merge(a, on=["game_id", "player_key"])
    if at == "asof":
        x = x[x.fetched_at <= x.asof_utc]
    else:  # closing: last is_closing row before tip
        x = x[x.is_closing.astype(bool) & (x.fetched_at <= x.tip_utc)]
    x = x.sort_values("fetched_at").drop_duplicates(["game_id", "player_key", "market", "book"], keep="last")
    x = x[~x.suspended.astype(bool)]
    two = x.over_price.notna() & x.under_price.notna() & (x.over_price.abs() <= 2000) & (x.under_price.abs() <= 2000)
    x = x[two | x.book.isin(DFS)].copy()
    io, iu = imp(x.over_price.fillna(-119)), imp(x.under_price.fillna(-119))
    x["nv_o"] = np.where(x.book.isin(DFS), 0.5, io / (io + iu))
    return x.drop(columns=["asof_utc", "tip_utc", "suspended", "is_closing"])

def surv_arr(drow, market, k):
    s = STATS.index(market); lo, n, off = drow["sf_lo"][s], drow["sf_n"][s], drow["sf_off"][s]
    if k < lo: return 1.0
    if k >= lo + n: return 0.0
    return drow["sf"][off + k - lo] / 10000.0

def sim_probs(x, D, prefix=""):
    """P(over), P(push) at each offer's line from dists (run_id/game/player). x needs run_id."""
    Dd = D.set_index(["run_id", "game_id", "player_key"])
    so, sl = [], []
    for r in x.itertuples():
        try: dr = Dd.loc[(r.run_id, r.game_id, r.player_key)]
        except KeyError: so.append(np.nan); sl.append(np.nan); continue
        k = int(np.floor(r.line)) + 1
        so.append(surv_arr(dr, r.market, k)); sl.append(surv_arr(dr, r.market, k - 1))
    so, sl = np.array(so), np.array(sl)
    isint = (x.line.to_numpy() == np.floor(x.line.to_numpy()))
    push = np.where(isint, sl - so, 0.0)
    x[prefix + "sim_o"] = so; x[prefix + "push"] = push
    return x
