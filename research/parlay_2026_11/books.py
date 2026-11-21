"""Per sportsbook: prop hold (closing two-way vig), how often it has the best price, and the EV lost when a pick is
forced onto that book (as inside a single-book parlay) instead of the best of all books. Closing lines, same line only."""
from pathlib import Path
import numpy as np, pandas as pd
HERE = Path(__file__).parent
DFS = {"prizepicks", "underdog"}
imp = lambda p: np.where(p < 0, -p / (100 - p), 100 / (p + 100))
dec = lambda p: np.where(p > 0, 1 + p / 100, 1 + 100 / -p)
L = pd.read_parquet(HERE / "closing.parquet")
L = L[~L.book.isin(DFS) & ~L.suspended.astype(bool) & L.over_price.notna() & L.under_price.notna() & (L.over_price.abs() <= 2000) & (L.under_price.abs() <= 2000)].copy()
L["hold"] = imp(L.over_price) + imp(L.under_price) - 1
k = ["game_id", "player_key", "market", "line"]
L["nv"] = imp(L.over_price) / (imp(L.over_price) + imp(L.under_price))
L["fair"] = L.groupby(k).nv.transform("mean"); L["n"] = L.groupby(k).book.transform("nunique")
S = L[L.n >= 4]
rows = []
for side, pc, fp in (("over", "over_price", S.fair), ("under", "under_price", 1 - S.fair)):
    x = S.assign(side=side, ev=fp * dec(S[pc]) - 1)
    x["best_ev"] = x.groupby(k).ev.transform("max")
    rows.append(x)
X = pd.concat(rows)
T = X.groupby("book").agg(props=("ev", "size"), hold=("hold", "mean"), ev=("ev", "mean"), best_share=("ev", lambda s: 0), loss=("best_ev", "mean"))
T["loss_vs_best"] = T.loss - T.ev
T["best_share"] = X.assign(b=X.ev >= X.best_ev - 1e-9).groupby("book").b.mean()
print("props at the same line on 4+ books (closing). hold = two-way vig; ev = avg EV vs consensus fair; loss_vs_best = EV given up vs best book\n")
print((T[["props", "hold", "ev", "best_share", "loss_vs_best"]] * [1, 100, 100, 100, 100]).round(2).sort_values("hold").to_string())
P = pd.read_parquet(HERE / "picks.parquet"); P = P[~P.book.isin(DFS) & P.result.isin(["win", "loss", "push"])]
print("\nour sportsbook picks by book (11/8-11/19):\n", P.groupby("book").agg(picks=("result", "size"), w=("result", lambda s: (s == "win").sum()), units=("profit", "sum"), ev=("ev", "mean")).round(3).to_string())
