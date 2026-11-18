"""Exp 3: strategies, walk-forward (fit on earlier dates only). Bets graded on results and on closing-line EV."""
from core import *
from scipy.special import logit, expit
from lr import logit_fit
import strat as T
M = T.M.copy()
cl = lambda v: logit(np.clip(np.asarray(v, float), 0.02, 0.98))
M = M[M.fair_am.notna()].reset_index(drop=True)
M["lf"] = cl(M.fair_am); M["lnv"] = cl(M.nv_o); M["d1"] = cl(M.sim1) - M.lf; M["d0"] = cl(M.sim0) - M.lf
for m in MK: M["m_" + m] = (M.market == m).astype(float)
M["y"] = (M.result == "over").astype(float)
dates = sorted(M.game_date.unique()); TEST0 = dates[7]
print("walk-forward test dates from", TEST0, "->", dates[-1], f"({len(dates) - 7} days)")

def wf(features, l2=1.0, min_train=7):
    """walk-forward P(over | no push) from a logistic on sportsbook rows (weight 1 / books per prop)."""
    out = np.full(len(M), np.nan)
    tr_all = M[~M.is_dfs & (M.result != "push")]
    w_all = 1 / tr_all.groupby(["game_id", "player_key", "market"]).book.transform("count")
    for i, d in enumerate(dates):
        if i < min_train: continue
        tr = tr_all[tr_all.game_date < d]; f = logit_fit(tr.y, tr[features], w=w_all[tr.index], l2=l2)
        te = M.game_date == d; out[te.to_numpy()] = f.predict(M.loc[te, features])
    return out, f

rows = []
def add(label, p, test_only=True, **kw):
    b = T.bets(M, p, **kw)
    if test_only: b = b[b.game_date >= TEST0]
    g = [T.grade(b, label)]
    g += [T.grade(b[b.src == "replay"], "   test 10/31-11/7"), T.grade(b[b.src == "live"], "   test 11/8-11/17")]
    rows.extend(g); return b

# baselines
if __name__ == "__main__": pass
add("S0 live rule (0.4 sim + 0.6 nv, 5pp)", 0.4 * M.sim0 + 0.6 * M.nv_o)
add("S1 same, sim without old recal map", 0.4 * M.sim1 + 0.6 * M.nv_o)
for w in (0.1, 0.2, 0.3):
    add(f"S2 blend w={w} sim1, 5pp", w * M.sim1 + (1 - w) * M.nv_o)
# stacked logistic models (walk-forward)
pA, fA = wf(["lf", "d1"]); print("A coef (last fit)", fA.params.round(3).to_dict())
pB, fB = wf(["lf", "d1", *[f"m_{m}" for m in MK[1:]]]); print("B coef", fB.params.round(3).to_dict())
pC, fC = wf(["lf"]);   print("C coef (market only)", fC.params.round(3).to_dict())
M["pA"], M["pB"], M["pC"] = pA, pB, pC
for thr in (0.03, 0.05, 0.08):
    add(f"A stack(mkt+sim) EV>={thr:.0%}", M.pA, rule="ev", thr=thr)
for thr in (0.03, 0.05, 0.08):
    add(f"B stack+market intercepts EV>={thr:.0%}", M.pB, rule="ev", thr=thr)
for thr in (0.03, 0.05):
    add(f"C market only (no sim) EV>={thr:.0%}", M.pC, rule="ev", thr=thr)
add("A edge>=3pp vs own nv", M.pA, rule="edge", thr=0.03)
T.table(rows)
M[["game_id", "player_key", "market", "book", "pA", "pB", "pC"]].to_parquet(HERE / "wf_preds.parquet")
