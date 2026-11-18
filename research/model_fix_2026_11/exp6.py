"""Exp 6: a rule picked without hindsight: c = k x walk-forward fitted c, per-market centering from past days,
1 bet per player-game, no Pinnacle bets. Compared with the live rule on the same test days."""
import contextlib, io
from core import *
from scipy.special import expit
import strat as T
with contextlib.redirect_stdout(io.StringIO()):
    import exp5
M, TEST0 = exp5.M, exp5.TEST0
rows = []
def run(lab, p, thr=0.03, per_player=1, filt=lambda x: x.book != "pinnacle", rule="ev"):
    b = T.bets(M, p, rule=rule, thr=thr, per_player=per_player, filt=filt); b = b[b.game_date >= TEST0]
    rows.append(T.grade(b, lab)); return b
live = run("LIVE RULE today (same days)", 0.4 * M.sim0 + 0.6 * M.nv_o, thr=0.05, per_player=None, filt=None, rule="edge")
res = {}
for k in (0.5, 0.6, 0.75, 1.0):
    for thr in (0.03, 0.04, 0.05):
        res[(k, thr)] = run(f"c = {k} x fitted, EV>={thr:.0%}", expit(M.lf + k * M.c_wf * M.dcm), thr=thr)
T.table(rows)
def daily(b, lab):
    d = b.groupby("game_date").apply(lambda g: pd.Series({"bets": len(g), "units": np.where(g.result == "push", 0, np.where(g.result == g.side, np.where(g.side == "over", g.pay_o, g.pay_u), -1)).sum(),
                                                         "closeEV": 100 * np.nanmean(np.where(g.side == "over", g.fair_close, 1 - g.fair_close) * (1 + np.where(g.side == "over", g.pay_o, g.pay_u)) - 1)}))
    print(f"\n{lab}: days up {(d.units > 0).sum()} of {len(d)}, days with +closeEV {(d.closeEV > 0).sum()} of {len(d)}")
    print(d.round(2).T.to_string())
daily(live, "LIVE RULE")
daily(res[(0.6, 0.04)], "c = 0.6 x fitted, EV>=4%")
pick = res[(0.6, 0.04)]
print("\nchosen: by side"); print(pd.DataFrame([T.grade(pick[pick.side == s], s) for s in ("over", "under")]).to_string(index=False))
print("bets per game max", pick.groupby("game_id").size().max(), " median price", np.median(np.where(pick.side == "over", pick.over_price, pick.under_price)))
pick.to_parquet(HERE / "bets_pick.parquet"); live.to_parquet(HERE / "bets_live.parquet")
