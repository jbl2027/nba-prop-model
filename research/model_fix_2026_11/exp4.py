"""Exp 4: where does the edge come from? line shopping alone (both sides), under effect alone, sim alone; caps; overs vs unders."""
from core import *
from scipy.special import logit, expit
import strat as T
from exp3 import M, TEST0, wf, cl
rows = []
def add(label, p, sub=None, **kw):
    b = T.bets(M, p, **kw); b = b[b.game_date >= TEST0]
    if sub is not None: b = sub(b)
    rows.append(T.grade(b, label)); return b
print("\n--- sources of edge (all walk-forward test days 11/1-11/17) ---")
# 1 pure line shopping: consensus fair at the offer's line, no intercept, no sim
for thr in (0.02, 0.03, 0.05):
    b = add(f"L line shopping only, EV>={thr:.0%}", M.fair_am, rule="ev", thr=thr)
    rows.append(T.grade(b[b.side == "over"], "     overs")); rows.append(T.grade(b[b.side == "under"], "     unders"))
# 2 under effect only: same consensus, minus k (logit) for overs
for k in (0.035, 0.07):
    add(f"U under effect only (shift {k}), median-book price", expit(M.lf - k), rule="ev", thr=0.02, filt=lambda x: x.book == "draftkings")
# 3 sim info only (no intercept): logit p = lf + 0.2 d1 (sim de-meaned walk-forward)
dm = M.groupby("game_date").d1.mean()   # daily mean lean; use expanding past mean
past = dm.expanding().mean().shift(1).reindex(M.game_date).to_numpy()
M["d1c"] = M.d1 - past
for c in (0.2,):
    for thr in (0.03, 0.05):
        b = add(f"S sim only (lf + {c} x centered gap), EV>={thr:.0%}", expit(M.lf + c * M.d1c), rule="ev", thr=thr)
        rows.append(T.grade(b[b.side == "over"], "     overs")); rows.append(T.grade(b[b.side == "under"], "     unders"))
# 4 full: sim + half / full under intercept
for k, lab in ((0.0, "no"), (0.04, "half"), (0.08, "full")):
    for thr in (0.04, 0.06):
        b = add(f"F sim(0.2 centered) + {lab} under shift, EV>={thr:.0%}", expit(M.lf + 0.2 * M.d1c - k), rule="ev", thr=thr)
        rows.append(T.grade(b[b.side == "over"], "     overs"))
T.table(rows)
