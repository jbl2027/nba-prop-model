"""Exp 1: what drives the under lean? recal map on/off, dispersion and minutes variants. Metrics at sportsbook lines."""
import time
from core import *
import simrun as S
P, D, G, L = load()
O = pd.read_parquet(HERE / "offers_graded.parquet")
O = O[~O.book.isin(DFS)].reset_index(drop=True)
x = S.inputs(P, D)
print("sim rows", len(x))
maps = S.CFG["recal_last"]["maps"]

def evaluate(name, F):
    po, pp = S.p_over(F, x, O)
    p = po / (1 - pp)
    ok = ~np.isnan(p)
    o = O[ok].assign(p=p[ok])
    o["blend"] = 0.4 * o.p + 0.6 * o.nv_o
    res = {}
    for per, g in [("all", o), *o.groupby("src")]:
        res[per] = {"n": len(g), "mean P(over)": g.p.mean(), "actual": g.over.mean(), "Brier sim": ((g.p - g.over) ** 2).mean(),
                    "Brier blend": ((g.blend - g.over) ** 2).mean(), "Brier mkt": ((g.nv_o - g.over) ** 2).mean()}
    r = pd.DataFrame(res).T.round(4); r.insert(0, "variant", name); print(r.to_string()); return o

t = time.time()
F0 = S.run(x, maps=maps); o0 = evaluate("V0 live (recal on)", F0)
# sanity vs stored probabilities
chk = O.assign(p_st=O.simp).merge(o0[["game_id", "player_key", "market", "book", "p"]], on=["game_id", "player_key", "market", "book"])
print("corr with stored sim", np.corrcoef(chk.p_st, chk.p)[0, 1].round(4), "mean diff", (chk.p - chk.p_st).mean().round(4), f"{time.time()-t:.0f}s")
F1 = S.run(x); evaluate("V1 no recal", F1)
import pickle; pickle.dump({"F0": F0, "F1": F1, "x": x}, open(HERE / "F01.pkl", "wb"))
