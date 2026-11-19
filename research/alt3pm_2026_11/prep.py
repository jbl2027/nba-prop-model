"""Offer table: every sportsbook 3PM alt rung (over k - 0.5) at the morning as-of, with
  sim      = morning Monte Carlo P(X >= k)
  mfair    = main-line consensus (no-vig, sportsbooks) carried to rung k by a logit shift of the sim curve
  cons     = median implied P across the OTHER sportsbooks' prices for the same rung (leave-one-out), + n books
  close    = same book's last price before tip; close_cons = median implied across all books' last pre-tip prices
  y        = actual threes >= k.
-> offers.parquet"""
import sys
from pathlib import Path
import numpy as np, pandas as pd
from scipy.special import logit, expit
HERE = Path(__file__).parent
P = pd.read_parquet(HERE / "proj.parquet"); G = pd.read_parquet(HERE / "actual.parquet")
L = pd.read_parquet(HERE / "lines.parquet"); A = pd.read_parquet(HERE / "alts.parquet")
DFS = {"prizepicks", "underdog"}
imp = lambda p: np.where(p < 0, -p / (100 - p), 100 / (p + 100))
pay = lambda p: np.where(p > 0, p / 100, 100 / -p)
cl = lambda v: logit(np.clip(np.asarray(v, float), 0.005, 0.995))
G = G[~G.did_not_play.astype(bool) & (G["min"].fillna(0) > 0) & ~G.dq_flag.fillna(False).astype(bool)]
act = G.set_index(["game_id", "player_key"])[["fg3m", "fg3a", "min"]]
key = ["game_id", "player_key"]
T = P[key + ["asof_utc", "tip_utc"]]

# ---- main line consensus at as-of and close (sportsbooks, two-sided)
def main_at(when):
    x = L.merge(T, on=key)
    x = x[x.fetched_at <= x.asof_utc] if when == "am" else x[x.fetched_at < x.tip_utc]
    x = x.sort_values("fetched_at").drop_duplicates(key + ["book"], keep="last")
    x = x[~x.suspended.astype(bool) & ~x.book.isin(DFS) & x.over_price.notna() & x.under_price.notna()
          & (x.over_price.abs() <= 2000) & (x.under_price.abs() <= 2000)].copy()
    io, iu = imp(x.over_price), imp(x.under_price); x["nv"] = io / (io + iu)
    return x[key + ["book", "line", "nv"]]
S = P.set_index(key)["S"]
def shift(m):
    """per player: logit delta so the sim curve matches each book's no-vig at its main line, averaged over books."""
    d = []
    for r in m.itertuples():
        s = S.get((r.game_id, r.player_key))
        if s is None: d.append(np.nan); continue
        k = int(np.floor(r.line)) + 1
        d.append(cl(r.nv) - cl(s[k]))
    m = m.assign(d=d)
    return m.groupby(key).agg(delta=("d", "mean"), main_line=("line", "median"), main_nv=("nv", "mean"), main_books=("book", "nunique"))
Mam = shift(main_at("am")); Mcl = shift(main_at("close")).add_suffix("_c")

# ---- alt offers
A = A[~A.book.isin(DFS) & A.over_price.notna() & (A.over_price.abs() <= 2000)].copy()
A["rung"] = np.round(A.line + 0.5).astype(int)
x = A.merge(T, on=key)
okey = key + ["book", "kind", "variant", "rung"]
am = x[x.fetched_at <= x.asof_utc].sort_values("fetched_at").drop_duplicates(okey, keep="last")
am = am[~am.suspended.astype(bool)]
op = x.sort_values("fetched_at").drop_duplicates(okey, keep="first").set_index(okey)["over_price"].rename("open_price")
cp = x[x.fetched_at < x.tip_utc].sort_values("fetched_at").drop_duplicates(okey, keep="last")
cp = cp[~cp.suspended.astype(bool)]
O = am[okey + ["over_price", "under_price", "fetched_at"]].rename(columns={"over_price": "price", "under_price": "u_price"})
O = O.join(op, on=okey).join(cp.set_index(okey)["over_price"].rename("close_price"), on=okey)
# one price per book-rung (milestone preferred over alternate when both exist): keep the best price
O = O.sort_values("price", ascending=False).drop_duplicates(key + ["book", "rung"])
O["imp"] = imp(O.price); O["imp_c"] = np.where(O.close_price.notna(), imp(O.close_price.fillna(100)), np.nan)
grp = O.groupby(key + ["rung"])
O["nb"] = grp.book.transform("nunique")
O["cons_all"] = grp.imp.transform("median")
def loo_median(s):
    v = s.to_numpy(); out = np.full(len(v), np.nan)
    for i in range(len(v)):
        o = np.delete(v, i)
        if len(o): out[i] = np.median(o)
    return pd.Series(out, index=s.index)
O["cons"] = grp.imp.transform(loo_median)
O["cons_min"] = grp.imp.transform("min")
O["cons_c"] = O.groupby(key + ["rung"]).imp_c.transform("median")
# sim + main-line fair
P2 = P.set_index(key)
O = O.join(P2[["player_name", "team", "game_date", "src", "p_play", "confidence", "proj_min", "proj_fg3a", "proj_fg3m",
               "is_home", "spread_home", "total"]], on=key)
O = O.join(Mam, on=key).join(Mcl, on=key)
O["sim"] = [S[(g, p)][k] if k < 16 else 0.0 for g, p, k in zip(O.game_id, O.player_key, O.rung)]
O["mfair"] = np.where(O.delta.notna(), expit(cl(O.sim) + O.delta.fillna(0)), np.nan)
O["mfair_c"] = np.where(O.delta_c.notna(), expit(cl(O.sim) + O.delta_c.fillna(0)), np.nan)
O = O.join(act, on=key)
O = O[O.fg3m.notna()].copy()
O["y"] = (O.fg3m >= O.rung).astype(int)
O["pay"] = pay(O.price)
O["profit"] = np.where(O.y == 1, O.pay, -1.0)
O = O[(O.p_play >= 0.9) & (O.confidence != "low")]
O.to_parquet(HERE / "offers.parquet")
print(len(O), "offers;", O.groupby(key + ["rung"]).ngroups, "player-rungs;", O.game_date.nunique(), "dates")
print(O.book.value_counts().to_string())
print(O[["sim", "mfair", "cons", "imp", "y"]].describe().round(3).to_string())
