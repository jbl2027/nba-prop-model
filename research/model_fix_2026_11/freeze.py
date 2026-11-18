"""Freeze the candidate rule's parameters on all data through 11/17 (for a clean 11/18-11/20 out-of-sample test)."""
import contextlib, io, json
from core import *
from lr import logit_fit
with contextlib.redirect_stdout(io.StringIO()):
    import exp3
M = exp3.M
sb = M[~M.is_dfs & (M.result != "push")]
w = 1 / sb.groupby(["game_id", "player_key", "market"]).book.transform("count")
cen = sb.groupby("market").apply(lambda g: float(np.average(g.d1, weights=w[g.index]))).to_dict()
dc = sb.d1 - sb.market.map(cen)
f = logit_fit(sb.y, pd.DataFrame({"lf": sb.lf, "dc": dc}), w=w)
rule = {"frozen": "2026-11-18, fit on 2026-10-25..2026-11-17 morning offers", "sim": "champion simulation WITHOUT the 2026-06 recal map (raw draws)",
        "center_by_market": {k: round(v, 4) for k, v in cen.items()}, "c_fitted": round(float(f.params["dc"]), 4), "shrink": 0.6,
        "c_used": round(0.6 * float(f.params["dc"]), 4), "p_over": "expit(logit(consensus fair P at the offer line) + c_used * (logit(sim P) - logit(consensus) - center[market]))",
        "bet": "EV at the offer's own price >= 4% (PrizePicks at -119); best offer per prop by EV; max 1 bet per player per game; never bet at Pinnacle (reference only)"}
print(json.dumps(rule, indent=1)); json.dump(rule, open(HERE / "frozen_rule.json", "w"), indent=1)
