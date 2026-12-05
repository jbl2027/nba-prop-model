import sys, pandas as pd, numpy as np
SP = sys.argv[1]
X = pd.read_parquet(SP + "/vers.parquet")
X = X[X.result.isin(["win", "loss", "push"])].copy()
key = ["game_id", "player_key", "market"]
M = X[X.version == "morning"]; P = X[X.version == "pre-tip"]
mk = set(map(tuple, M[key].values))
P = P.assign(in_morning=[tuple(r) in mk for r in P[key].values])
ms = set(map(tuple, M[key + ["model_side"]].values))
P["same_side"] = [tuple(r) in ms for r in P[key + ["model_side"]].values]
def s(x, lab):
    if not len(x): print(lab, "none"); return
    w, l, pu = (x.result == "win").sum(), (x.result == "loss").sum(), (x.result == "push").sum()
    st = len(x); pr = x.profit.sum()
    clv = x.price_clv.dropna()
    print(f"{lab:44s} {w}-{l}-{pu}  units {pr:+6.1f}  ROI {100*pr/st:+5.1f}%  avg EV {100*x.ev.mean():4.1f}%  beat close {100*(clv>0).mean():3.0f}% (n {len(clv)})  daily {st/x.game_date.nunique():.1f}")
s(M, "MORNING flags (the record)")
s(P, "PRE-TIP flags, all")
s(P[P.in_morning & P.same_side], "pre-tip, already a morning flag")
s(P[~P.in_morning], "pre-tip NEW (not flagged in the morning)")
N = P[~P.in_morning]
s(N[N.book == "prizepicks"], "  new, PrizePicks")
s(N[N.book != "prizepicks"], "  new, sportsbooks")
s(N[N.best_play.astype(bool)], "  new, best plays")
s(N[N.ev >= 0.06], "  new, EV >= 6%")
print(N.groupby("market").profit.agg(["size", "sum"]).round(1).to_string())
