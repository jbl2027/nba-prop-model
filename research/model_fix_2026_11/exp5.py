"""Exp 5: robustness of S (centered sim gap, weight c, no under shift)."""
from core import *
from scipy.special import logit, expit
from lr import logit_fit
import strat as T
import exp3
M, TEST0, dates = exp3.M, exp3.TEST0, exp3.dates
rows = []
def G(b, lab): rows.append(T.grade(b, lab))
# fully walk-forward: centering per market from past days; weight c fitted on past days with lf offset (logit p = lf + a + c d)
M["cen_mkt"] = np.nan; M["c_wf"] = np.nan
sb = M[~M.is_dfs & (M.result != "push")]
w_all = 1 / sb.groupby(["game_id", "player_key", "market"]).book.transform("count")
for i, d in enumerate(dates):
    if i < 7: continue
    tr = sb[sb.game_date < d]; te = M.game_date == d
    cen = tr.groupby("market").apply(lambda g: np.average(g.d1, weights=w_all[g.index]))
    M.loc[te, "cen_mkt"] = M.loc[te, "market"].map(cen).to_numpy()
    dc = tr.d1 - tr.market.map(cen)
    # logistic with offset lf: fit y ~ a + c*dc using offset via augmented IRLS (quick: fit on [lf, dc] and use c)
    f = logit_fit(tr.y, pd.DataFrame({"lf": tr.lf, "dc": dc}), w=w_all[tr.index])
    M.loc[te, "c_wf"] = f.params["dc"]
print("walk-forward weight c by test date:", M.groupby("game_date").c_wf.first().dropna().round(3).to_dict())
M["dcm"] = M.d1 - M.cen_mkt
base = lambda c=0.2, cen="dcm": expit(M.lf + c * M[cen])
def run(lab, p, thr=0.03, **kw):
    b = T.bets(M, p, rule="ev", thr=thr, **kw); b = b[b.game_date >= TEST0]; G(b, lab); return b
b0 = run("S* per-market centered, c=0.2, EV>=3%", base())
G(b0[b0.src == "replay"], "   test 11/1-11/7"); G(b0[b0.src == "live"], "   test 11/8-11/17")
bw = run("S* fully walk-forward c, EV>=3%", expit(M.lf + M.c_wf * M.dcm))
for c in (0.1, 0.15, 0.25, 0.3, 0.4): run(f"   c={c}", base(c))
for thr in (0.02, 0.04, 0.05, 0.07, 0.10): run(f"   EV>={thr:.0%}", base(), thr=thr)
run("   sportsbooks only (no PrizePicks)", base(), filt=lambda x: ~x.is_dfs)
run("   max 1 bet per player-game", base(), per_player=1)
run("   max 2 per player-game", base(), per_player=2)
run("   P(play)>=0.9 & not low confidence", base(), filt=lambda x: (x.p_play >= 0.9) & (x.confidence != "low"))
run("   only books with 3+ others at same line", base(), filt=lambda x: x.nsame_am >= 3)
T.table(rows)
b0.to_parquet(HERE / "bets_S.parquet")
