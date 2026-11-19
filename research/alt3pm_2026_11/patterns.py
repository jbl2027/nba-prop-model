"""Pattern search like the main-line research: segments of the market-anchored rule (model B, walk-forward) and of
'every rung at best price', found on the first half (10/30-11/8) and checked on the second half (11/9-11/18).
Also: the sim's extra information (coefficient + t) and the baseline drift of alt prices into the close."""
from pathlib import Path
import numpy as np, pandas as pd
from lr import logit_fit
pd.set_option("display.width", 250)
HERE = Path(__file__).parent
O = pd.read_parquet(HERE / "scored.parquet")
PK = ["game_id", "player_key", "rung"]
U = O.drop_duplicates(PK)
RUNGS = [f"r{k}" for k in range(2, 8)]
f = logit_fit(U.y, U[["l_mf", "sgap", "agap"] + RUNGS])
print("full fit: coef / t")
print(pd.DataFrame({"coef": f.params, "t": f.params / f.bse}).round(3).T.to_string())
f2 = logit_fit(U.y, U[["l_mf", "sgap"] + RUNGS])
print("sim gap only:", round(f2.params["sgap"], 3), "t", round(f2.params["sgap"] / f2.bse["sgap"], 2))

# every offer at best price per player-rung (all days) + derived features
B = O.sort_values("price", ascending=False).drop_duplicates(PK).copy()
B["half"] = np.where(B.game_date <= "2026-11-08", "H1", "H2")
B["edgeB"] = B.mfair * (1 + B.pay) - 1                  # value vs the main-line fair (uncalibrated)
B["shop"] = B.cons - B.imp                              # how much better than the other books (pp)
B["vol"] = pd.cut(B.proj_fg3a, [0, 3, 5, 7, 20], labels=["<3 3PA", "3-5", "5-7", "7+"])
B["side_sp"] = np.where(B.is_home.astype(bool), B.spread_home, -B.spread_home)
B["fav"] = pd.cut(B.side_sp, [-30, -7, -2.5, 2.5, 7, 30], labels=["fav 7+", "fav 3-7", "pick", "dog 3-7", "dog 7+"])
B["tot"] = pd.cut(B.total, [0, 225, 235, 300], labels=["tot<225", "225-235", "235+"])
B["pr"] = pd.cut(B.price, [-3000, -200, 100, 300, 600, 1200, 5000], labels=["<-200", "-200..+100", "+100..300", "+300..600", "+600..1200", "1200+"])
B["dist"] = pd.cut(B.rung - B.main_line, [-10, -1, 0, 1, 2, 10], labels=["<=-1.5 below", "-0.5", "+0.5", "+1.5", "+2.5 up"])
B["shopb"] = pd.cut(B.shop, [-1, 0.005, 0.02, 0.05, 1], labels=["<0.5pp", "0.5-2pp", "2-5pp", "5pp+"])
B["eb"] = pd.cut(B.edgeB, [-1, -0.1, 0, 0.05, 0.1, 10], labels=["<-10%", "-10..0", "0..5%", "5..10%", "10%+"])
B["sg"] = pd.qcut(B.sgap, 4, labels=["sim<<mkt", "sim<mkt", "sim>mkt", "sim>>mkt"])

def rec(g):
    return pd.Series({"n": len(g), "hit%": 100 * g.y.mean(), "fair%": 100 * g.mfair.mean(), "ROI%": 100 * g.profit.mean(),
                      "se": 100 * g.profit.std() / np.sqrt(max(len(g), 1)),
                      "moved%": 100 * ((g.imp_c - g.imp) > 0).sum() / max(1, ((g.imp_c - g.imp) != 0).sum())})
for col in ["r", "pr", "book", "vol", "fav", "tot", "dist", "shopb", "eb", "sg"]:
    t = B.groupby([col, "half"], observed=True).apply(rec).unstack("half")
    t = t[[("n", "H1"), ("n", "H2"), ("ROI%", "H1"), ("ROI%", "H2"), ("se", "H2"), ("hit%", "H2"), ("fair%", "H2"), ("moved%", "H2")]]
    print(f"\n== {col}\n" + t.round(1).to_string())
# rungs 2-4 only, by value vs main fair
m = B[B.r.between(2, 4)]
print("\n== rungs 2-4, value vs main-line fair\n" + m.groupby(["eb", "half"], observed=True).apply(rec).unstack("half").round(1).to_string())
B.to_parquet(HERE / "best.parquet")
