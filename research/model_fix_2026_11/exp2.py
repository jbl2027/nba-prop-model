"""Exp 2: (a) is the under effect steady? (b) does the sim add information beyond the market? (c) does it predict line moves?"""
from core import *
from scipy.special import logit, expit
from lr import logit_fit, ols
M = pd.read_parquet(HERE / "master.parquet")
o = M[(M.result != "push") & ~M.book.isin(DFS) & M.fair_close.notna() & M.fair_am.notna() & M.sim1.notna()].copy()
o["y"] = (o.result == "over").astype(float)
# one row per prop (consensus), so books don't multiply the sample
p = o.groupby(["game_id", "player_key", "market", "line"]).agg(y=("y", "first"), fam=("fair_am", "first"), fcl=("fair_close", "first"), s1=("sim1", "mean"), s0=("sim0", "mean"),
      src=("src", "first"), date=("game_date", "first"), nv=("nv_o", "mean")).reset_index()
p = p.sort_values("line").drop_duplicates(["game_id", "player_key", "market"])  # one line per prop
print("props", len(p))
print("\n(a) over rate vs market by date")
d = p.groupby("date").agg(n=("y", "size"), actual=("y", "mean"), fair_am=("fam", "mean"), fair_close=("fcl", "mean"), sim=("s1", "mean"))
d["act-close"] = d.actual - d.fair_close
print(d.round(3).to_string()); print("days with unders beating close:", (d["act-close"] < 0).sum(), "of", len(d), " mean", d["act-close"].mean().round(4), "sd", d["act-close"].std().round(4))
print(p.groupby("market").apply(lambda g: pd.Series({"n": len(g), "act-close": g.y.mean() - g.fcl.mean(), "act-am": g.y.mean() - g.fam.mean()})).round(4))
cl = lambda v: logit(np.clip(v, 0.02, 0.98))
p["lf"], p["lc"], p["d1"], p["d0"] = cl(p.fam), cl(p.fcl), cl(p.s1) - cl(p.fam), cl(p.s0) - cl(p.fam)
ll = lambda y, q: -np.mean(y * np.log(q) + (1 - y) * np.log(1 - q))
print("\n(b) information: logistic fits on replay (10/25-11/7), scored on live (11/8-17); log-loss (lower better)")
tr, te = p[p.src == "replay"], p[p.src == "live"]
for name, cols in [("market am", ["lf"]), ("market am + sim gap", ["lf", "d1"]), ("market close", ["lc"]), ("market close + sim gap", ["lc", "d1"])]:
    f = logit_fit(tr.y, tr[cols]); q = f.predict(te[cols])
    print(f"  {name:24s} coef {dict(f.params.round(3))}  p-values {dict(f.pvalues.round(4))}  test LL {ll(te.y, q):.5f}")
print("  raw market am test LL", round(ll(te.y, te.fam.clip(.02, .98)), 5), " raw close", round(ll(te.y, te.fcl.clip(.02, .98)), 5))
print("\n   full sample (both periods) fit, to see coefficients:")
for cols in (["lf", "d1"], ["lc", "d1"]):
    f = logit_fit(p.y, p[cols]); print("  ", dict(f.params.round(3)), dict(f.bse.round(3)))
print("\n(c) does the sim gap predict the market move (logit close - logit am)?")
p["mv"] = p.lc - p.lf
b_, t_, r2 = ols(p.mv, p[["d1"]]); print("  slope", b_.round(4).to_dict(), "t", t_.round(1).to_dict(), "R2", round(r2, 4))
p["gb"] = pd.cut(p.d1 * 0.25 * 100, [-50, -15, -10, -5, -2.5, 2.5, 5, 10, 15, 50])   # ~pp gap
print(p.groupby("gb", observed=True).apply(lambda g: pd.Series({"props": len(g), "mean move (pp)": 100 * (g.fcl - g.fam).mean(), "act - am (pp)": 100 * (g.y - g.fam).mean(), "act - close (pp)": 100 * (g.y - g.fcl).mean()})).round(2))
p.drop(columns=["gb"]).to_parquet(HERE / "props.parquet")
