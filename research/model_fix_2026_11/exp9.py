"""Exp 9: the rule exactly as the SQL will compute it (stored projection_dists, live recal included), walk-forward,
two tiers, then freeze SQL parameters on all data.
Per offer row (main line per book): sc = P(over | no push) at its own line from the stored distribution.
Consensus adjustment per prop = mean over sportsbook rows of (no-vig over - sc). fair(L) = clip(sc(L) + adj, .02, .98).
p = expit(logit fair + c (logit sc - logit fair - center[market])). EV = (1 - push)(p_side x decimal - 1).
Bet: EV >= thr, not Pinnacle, best offer per prop, only the player's top prop per game."""
import json
from core import *
from scipy.special import logit, expit
from lr import logit_fit
import strat as T
P, D, G, L = load()
M = T.M.copy()
# stored distribution probabilities at each row's own line
o = sim_probs(M[["game_id", "player_key", "market", "line", "run_id"]].copy(), D, prefix="st_")
M["push_st"] = o.st_push.to_numpy()
M["sc"] = np.clip(o.st_sim_o.to_numpy() / np.where(o.st_push < 1, 1 - o.st_push, 1), 0.02, 0.98)
M = M[np.isfinite(M.sc)].reset_index(drop=True)
KEY = ["game_id", "player_key", "market"]
sb = ~M.is_dfs
M["adj_i"] = np.where(sb, M.nv_o - M.sc, np.nan)
M["adj"] = M.groupby(KEY).adj_i.transform("mean")
M = M[M.adj.notna()].reset_index(drop=True)
M["fair"] = np.clip(M.sc + M.adj, 0.02, 0.98)
cl = lambda v: logit(np.clip(np.asarray(v, float), 0.02, 0.98))
M["lf"] = cl(M.fair); M["d"] = cl(M.sc) - M.lf; M["y"] = (M.result == "over").astype(float)
print("corr fair (SQL math) vs research fair_am:", np.corrcoef(M.fair[M.fair_am.notna()], M.fair_am[M.fair_am.notna()])[0, 1].round(4))
dates = sorted(M.game_date.unique()); TEST0 = dates[7]
fit = M[sb[M.index] if False else ~M.is_dfs & (M.result != "push")]
w = 1 / fit.groupby(KEY).book.transform("count")
M["cen"] = np.nan; M["cfit"] = np.nan
def fit_on(tr, wt):
    cen = tr.groupby("market").apply(lambda g: float(np.average(g.d, weights=wt[g.index])))
    f = logit_fit(tr.y, pd.DataFrame({"lf": tr.lf, "dc": tr.d - tr.market.map(cen)}), w=wt)
    return cen, float(f.params["dc"])
for i, d in enumerate(dates):
    if i < 7: continue
    tr = fit[fit.game_date < d]; cen, c = fit_on(tr, w[tr.index]); te = M.game_date == d
    M.loc[te, "cen"] = M.loc[te, "market"].map(cen).to_numpy(); M.loc[te, "cfit"] = c

def flags(k, thr):
    p = expit(M.lf + k * M.cfit * (M.d - M.cen))
    dec_o = 1 + M.pay_o; dec_u = 1 + M.pay_u
    ev_o = (1 - M.push_st) * (p * dec_o - 1); ev_u = (1 - M.push_st) * ((1 - p) * dec_u - 1)
    x = M.assign(p=p, side=np.where(ev_o >= ev_u, "over", "under"), ev=np.maximum(ev_o, ev_u))
    x["edge"] = x.ev
    x = x[(x.book != "pinnacle")]
    x["prop_best"] = x.groupby(KEY).ev.transform("max")
    top = x.drop_duplicates(KEY).sort_values(["prop_best", "market"], ascending=[False, True]).drop_duplicates(["game_id", "player_key"])[KEY]
    x = x.merge(top, on=KEY)
    x = x[x.ev >= thr].sort_values("ev", ascending=False).drop_duplicates(KEY)
    return x[x.game_date >= TEST0]
rows = []
for lab, k, thr in (("BEST tier: 0.6 x c, EV>=4%", 0.6, 0.04), ("EDGE tier: 0.75 x c, EV>=3%", 0.75, 0.03)):
    b = flags(k, thr)
    rows += [T.grade(b, lab), T.grade(b[b.src == "replay"], "   11/1-11/7"), T.grade(b[b.src == "live"], "   11/8-11/17"),
             T.grade(b[b.side == "over"], "   overs"), T.grade(b[b.side == "under"], "   unders")]
T.table(rows)
cen, c = fit_on(fit, w)
params = {"fit_through": str(dates[-1]), "c_fit": round(c, 4), "center": {k: round(v, 4) for k, v in cen.items()},
          "best": {"shrink": 0.6, "ev_min": 0.04}, "edge": {"shrink": 0.75, "ev_min": 0.03}}
print(json.dumps(params, indent=1)); json.dump(params, open(HERE / "sql_params.json", "w"), indent=1)
