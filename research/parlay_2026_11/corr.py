"""Leg correlation from closing markets: every prop with a two-sided sportsbook closing line, outcome vs the consensus
no-vig P(over). Residual r = y - p; pair correlation by relationship (same player / teammates / opponents) x stat pair.
Joint lift = P(both overs) / (p1 p2) from the residuals: P(both) = p1 p2 + cov."""
from pathlib import Path
import numpy as np, pandas as pd
HERE = Path(__file__).parent
pd.set_option("display.width", 250)
DFS = {"prizepicks", "underdog"}
MK = ["pts", "reb", "ast", "fg3m", "pra"]
imp = lambda p: np.where(p < 0, -p / (100 - p), 100 / (p + 100))

def props():
    L = pd.read_parquet(HERE / "closing.parquet"); G = pd.read_parquet(HERE / "box.parquet"); g = pd.read_parquet(HERE / "games.parquet")
    L = L[~L.book.isin(DFS) & L.market.isin(MK) & ~L.suspended.astype(bool) & L.over_price.notna() & L.under_price.notna()
          & (L.over_price.abs() <= 2000) & (L.under_price.abs() <= 2000)].copy()
    io, iu = imp(L.over_price), imp(L.under_price); L["nv"] = io / (io + iu)
    mode = L.groupby(["game_id", "player_key", "market"]).line.agg(lambda s: s.mode().iloc[0]).rename("ml")
    L = L.join(mode, on=["game_id", "player_key", "market"]); L = L[L.line == L.ml]
    X = L.groupby(["game_id", "player_key", "market"]).agg(line=("line", "first"), p=("nv", "mean"), books=("book", "nunique"), game_date=("game_date", "first")).reset_index()
    G = G[~G.did_not_play.astype(bool) & (G["min"].fillna(0) > 0) & ~G.dq_flag.fillna(False).astype(bool)].copy()
    G["reb"] = G.oreb + G.dreb; G["pra"] = G.pts + G.reb + G.ast
    G = pd.concat([G.assign(player_key=G.nba_player_id.astype("Int64").astype(str)), G.assign(player_key="e:" + G.espn_player_id.astype(str))]).drop_duplicates(["game_id", "player_key"])
    V = G.melt(id_vars=["game_id", "player_key", "team"], value_vars=MK, var_name="market", value_name="actual")
    X = X.merge(V, on=["game_id", "player_key", "market"])
    X = X[X.actual != X.line].copy(); X["y"] = (X.actual > X.line).astype(float)
    # renormalize p | no push is skipped: half lines dominate; integer lines dropped where pushed
    X["r"] = X.y - X.p
    return X, g

if __name__ == "__main__":
    X, g = props()
    print("props", len(X), "games", X.game_id.nunique(), "mean p", round(X.p.mean(), 3), "over rate", round(X.y.mean(), 3))
    print("calibration (closing consensus): by p decile\n", X.groupby(pd.qcut(X.p, 5)).agg(n=("y", "size"), p=("p", "mean"), hit=("y", "mean")).round(3).to_string())
    M = X.merge(X, on="game_id", suffixes=("1", "2"))
    M = M[(M.player_key1 < M.player_key2) | ((M.player_key1 == M.player_key2) & (M.market1 < M.market2))]
    M["rel"] = np.where(M.player_key1 == M.player_key2, "same player", np.where(M.team1 == M.team2, "teammates", "opponents"))
    M["pair"] = [" & ".join(sorted((a, b))) for a, b in zip(M.market1, M.market2)]
    M["rr"] = M.r1 * M.r2
    sd = X.r.std()
    def agg(x):
        cov = x.rr.mean(); s1, s2 = x.r1.std(), x.r2.std()
        both = (x.p1 * x.p2).mean() + cov
        return pd.Series({"pairs": len(x), "corr": cov / (s1 * s2), "se": x.rr.std() / np.sqrt(len(x)) / (s1 * s2),
                          "lift_oo": both / (x.p1 * x.p2).mean(), "lift_ou": ((x.p1 * (1 - x.p2)).mean() - cov) / (x.p1 * (1 - x.p2)).mean()})
    T = M.groupby(["rel", "pair"]).apply(agg).round(3)
    print("\nresidual correlation of outcomes (y - consensus p); lift_oo = P(both overs)/independent, lift_ou = over1 & under2\n", T.to_string())
    print("\nby relationship (all stat pairs)\n", M.groupby("rel").apply(agg).round(3).to_string())
    T.to_csv(HERE / "corr_table.csv")
