"""Candidate rules on the best price per player-rung, both halves + per day. Close EV = EV of the bet price if the
CLOSING main-line consensus (moved to the rung with the sim shape, uncalibrated) is the truth: independent of the
alt book's own close."""
from pathlib import Path
import numpy as np, pandas as pd
pd.set_option("display.width", 250)
HERE = Path(__file__).parent
B = pd.read_parquet(HERE / "best.parquet")
B["cev"] = B.mfair_c * (1 + B.pay) - 1

def rec(g, lab):
    dd = g.groupby("game_date").profit.sum()
    c = g.imp_c - g.imp
    return {"rule": lab, "bets": len(g), "/day": round(len(g) / B.game_date.nunique(), 1), "hit%": round(100 * g.y.mean(), 1),
            "fair%": round(100 * g.mfair.mean(), 1), "med price": int(g.price.median()), "units": round(g.profit.sum(), 1),
            "ROI%": round(100 * g.profit.mean(), 1), "se": round(100 * g.profit.std() / np.sqrt(len(g)), 1),
            "close EV%": round(100 * g.cev.mean(), 2), "+ days": f"{(dd > 0).sum()}/{len(dd)}",
            "moved%": round(100 * (c > 0).sum() / max(1, (c != 0).sum()), 1)}
C = {
    "R0 every rung": lambda x: x.price > -100000,
    "R1 value vs main fair >= 0": lambda x: x.edgeB >= 0,
    "R1 + price <= +600": lambda x: (x.edgeB >= 0) & (x.price <= 600),
    "R2 value >= 0 & shop >= 2pp": lambda x: (x.edgeB >= 0) & (x.shop >= 0.02),
    "R3 value >= 2%": lambda x: x.edgeB >= 0.02,
    "R3 + price <= +600": lambda x: (x.edgeB >= 0.02) & (x.price <= 600),
    "R4 shop >= 2pp, price <= +600": lambda x: (x.shop >= 0.02) & (x.price <= 600),
    "R5 value >= -3% & shop >= 2pp, <= +600": lambda x: (x.edgeB >= -0.03) & (x.shop >= 0.02) & (x.price <= 600),
}
rows = []
for lab, f in C.items():
    g = B[f(B)]
    rows += [rec(g, lab), rec(g[g.half == "H1"], "   10/30-11/8"), rec(g[g.half == "H2"], "   11/9-11/18")]
print(pd.DataFrame(rows).to_string(index=False))
g = B[(B.edgeB >= 0) & (B.price <= 600)]
print("\nR1+<=600 by rung\n", g.groupby("r").apply(lambda x: pd.Series(rec(x, ""))).drop(columns="rule").to_string())
print("\nR1+<=600 by book\n", g.groupby("book").apply(lambda x: pd.Series(rec(x, ""))).drop(columns="rule").to_string())
print("\nR1+<=600 per day\n", g.groupby("game_date").agg(n=("y", "size"), units=("profit", "sum")).round(1).T.to_string())
print("\nplayers with 2+ rungs same game:", (g.groupby(["game_id", "player_key"]).size() > 1).sum(), "of", g.groupby(["game_id", "player_key"]).ngroups)
one = g.sort_values("edgeB", ascending=False).drop_duplicates(["game_id", "player_key"])
print(pd.DataFrame([rec(one, "R1+<=600, one rung per player"), rec(one[one.half == "H1"], "  H1"), rec(one[one.half == "H2"], "  H2")]).to_string(index=False))
# live tracker overlap: how did the live rule's plays do that R1 would NOT take?
g.to_parquet(HERE / "cand_r1.parquet")
