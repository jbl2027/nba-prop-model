"""Diagnosis: mean bias, projection vs line, MAE vs line, live sim coverage."""
from core import *
P, D, G, L = load()
P["period"] = np.where(P.src == "live", "live 11/8-17", "replay 10/25-11/7")
J = P.merge(G[["game_id", "player_key", "min", *MK, "fg2a", "fg3a", "fta", "oreb", "dreb", "stl", "blk", "tov"]].rename(columns=lambda c: c if c in ("game_id", "player_key") else "a_" + c), on=["game_id", "player_key"])
J = J[J.p_play >= 0.5]
print("== 1. mean bias (actual - projection), played players with P(play) >= 0.5")
rows = []
for per, g in J.groupby("period"):
    for s in ["min", *MK, "fg2a", "fg3a", "fta", "oreb", "dreb"]:
        e = g["a_" + s] - g["proj_" + s]
        rows.append({"period": per, "stat": s, "n": len(g), "mean_proj": g["proj_" + s].mean(), "mean_act": g["a_" + s].mean(), "bias": e.mean(), "bias_%": 100 * e.mean() / g["proj_" + s].mean(), "mae": e.abs().mean()})
print(pd.DataFrame(rows).round(3).pivot(index="stat", columns="period", values=["bias", "bias_%", "mae"]).round(3))
# bias by projected minutes
J["mb"] = pd.cut(J.proj_min, [0, 15, 24, 32, 60])
print("\nbias by projected minutes (pts, min)")
print(J.groupby(["period", "mb"], observed=True).apply(lambda g: pd.Series({"n": len(g), "min": (g.a_min - g.proj_min).mean(), "pts": (g.a_pts - g.proj_pts).mean(), "pra": (g.a_pra - g.proj_pra).mean()})).round(2))
# per-minute rate bias (actual per-min vs projected per-min, given actual minutes)
J["rate_pts"] = J.proj_pts / J.proj_min
print("\nrate-only bias: actual pts - proj_rate x actual min  (removes minutes error)")
print(J.groupby("period").apply(lambda g: pd.Series({"pts": (g.a_pts - g.rate_pts * g.a_min).mean(), "reb": (g.a_reb - g.proj_reb / g.proj_min * g.a_min).mean(), "ast": (g.a_ast - g.proj_ast / g.proj_min * g.a_min).mean(), "fg3m": (g.a_fg3m - g.proj_fg3m / g.proj_min * g.a_min).mean()})).round(3))

print("\n== 2. projection vs consensus sportsbook line (median of books at as-of)")
O = offers(P, L)
sb = O[~O.book.isin(DFS)]
cons = sb.groupby(["game_id", "player_key", "market"]).agg(line=("line", "median"), nv_o=("nv_o", "mean"), nbooks=("book", "nunique")).reset_index()
C = cons.merge(P[["game_id", "player_key", "period", "run_id", *[f"proj_{m}" for m in MK], "p_play", "confidence"]], on=["game_id", "player_key"])
C["proj"] = [getattr(r, "proj_" + r.market) for r in C.itertuples()]
C = C.merge(G[["game_id", "player_key", *MK]].melt(["game_id", "player_key"], var_name="market", value_name="act"), on=["game_id", "player_key", "market"], how="left")
C["mean_x10"] = None
Dm = D.set_index(["run_id", "game_id", "player_key"])["mean_x10"]
Dq = D.set_index(["run_id", "game_id", "player_key"])["q"]
C["sim_mean"] = [Dm.get((r.run_id, r.game_id, r.player_key), [np.nan] * 12)[STATS.index(r.market)] / 10 if (r.run_id, r.game_id, r.player_key) in Dm.index else np.nan for r in C.itertuples()]
C["sim_med"] = [Dq.get((r.run_id, r.game_id, r.player_key))[STATS.index(r.market) * 5 + 2] if (r.run_id, r.game_id, r.player_key) in Dq.index else np.nan for r in C.itertuples()]
C.to_parquet(HERE / "cons.parquet")
pl = C.dropna(subset=["act"])
pl = pl[pl.p_play >= 0.9]
def summ(g):
    return pd.Series({"props": len(g), "proj-line": (g.proj - g.line).mean(), "sim_med-line": (g.sim_med - g.line).mean(), "%proj<line": 100 * (g.proj < g.line).mean(),
                      "act-line": (g.act - g.line).mean(), "%act<line": 100 * (g.act < g.line).mean(), "%act>line": 100 * (g.act > g.line).mean(),
                      "MAE proj": (g.act - g.proj).abs().mean(), "MAE simmed": (g.act - g.sim_med).abs().mean(), "MAE line": (g.act - g.line).abs().mean(), "mkt P(over)": g.nv_o.mean()})
print(pl.groupby("period").apply(summ).round(3).T)
print(pl.groupby("market").apply(summ).round(3))
print("\n== 3. live sim coverage (quantiles p10/p25/p50/p75/p90 from dists, played)")
Q = P[["run_id", "game_id", "player_key", "period", "p_play"]].merge(D[["run_id", "game_id", "player_key", "q"]], on=["run_id", "game_id", "player_key"]).merge(G[["game_id", "player_key", *STATS[:8], "pra", "pr", "pa", "ra"]], on=["game_id", "player_key"])
Q = Q[Q.p_play >= 0.9]
rows = []
for per, g in Q.groupby("period"):
    qa = np.stack(g.q.to_numpy())
    for i, s in enumerate(STATS):
        if s in ("stl", "blk", "tov"): continue
        y = g[s].to_numpy(float); q = qa[:, i * 5:(i + 1) * 5]
        # discrete: count half at ties
        def cov(lo, hi): return np.mean(((y > q[:, lo]) & (y < q[:, hi])) + 0.5 * ((y == q[:, lo]) | (y == q[:, hi])))
        rows.append({"period": per, "stat": s, "n": len(y), "below p50": 100 * np.mean((y < q[:, 2]) + 0.5 * (y == q[:, 2])), "cov50 (p25-p75)": 100 * cov(1, 3), "cov80 (p10-p90)": 100 * cov(0, 4), "below p10": 100 * np.mean((y < q[:, 0]) + .5 * (y == q[:, 0])), "above p90": 100 * np.mean((y > q[:, 4]) + .5 * (y == q[:, 4]))})
print(pd.DataFrame(rows).round(1).to_string(index=False))
