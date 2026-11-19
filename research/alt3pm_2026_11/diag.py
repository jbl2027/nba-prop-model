"""Which probability predicts alt 3PM rung hits best? Calibration, log loss by rung; one row per player-rung
(the median-priced book) so books don't multiply the count."""
from pathlib import Path
import numpy as np, pandas as pd
pd.set_option("display.width", 250)
HERE = Path(__file__).parent
O = pd.read_parquet(HERE / "offers.parquet")
O = O[O.mfair.notna()]
U = O.sort_values("imp").groupby(["game_id", "player_key", "rung"]).nth(len(O) // 10**9)  # placeholder
U = O.groupby(["game_id", "player_key", "rung"]).agg(y=("y", "first"), sim=("sim", "first"), mfair=("mfair", "first"),
        cons=("cons_all", "first"), best=("cons_min", "first"), nb=("nb", "first"), date=("game_date", "first"),
        cons_c=("cons_c", "first"), mfair_c=("mfair_c", "first")).reset_index()
ll = lambda p, y: -np.mean(y * np.log(np.clip(p, 1e-4, 1)) + (1 - y) * np.log(np.clip(1 - p, 1e-4, 1)))
U["rb"] = U.rung.clip(upper=7)
rows = []
for r, g in list(U.groupby("rb")) + [("all", U)]:
    rows.append({"rung": r, "n": len(g), "hit%": 100 * g.y.mean(), "sim%": 100 * g.sim.mean(), "mainfair%": 100 * g.mfair.mean(),
                 "altmkt(vig)%": 100 * g.cons.mean(), "best price imp%": 100 * g.best.mean(),
                 "LL sim": ll(g.sim, g.y), "LL mainfair": ll(g.mfair, g.y), "LL altmkt": ll(g.cons, g.y)})
print(pd.DataFrame(rows).round(3).to_string(index=False))
# by date: is the sim's overstatement steady?
d = U.groupby("date").apply(lambda g: pd.Series({"n": len(g), "hit": g.y.mean(), "sim": g.sim.mean(), "mfair": g.mfair.mean(), "mkt": g.cons.mean()}))
print(d.round(3).to_string())
# sim - mfair gap buckets: does the gap carry information beyond the main-line fair?
U["gap"] = U.sim - U.mfair
U["gb"] = pd.qcut(U.gap, 5)
print(U.groupby("gb").apply(lambda g: pd.Series({"n": len(g), "hit": g.y.mean(), "sim": g.sim.mean(), "mfair": g.mfair.mean(), "mkt": g.cons.mean()})).round(3).to_string())
