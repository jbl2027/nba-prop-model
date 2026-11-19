"""Walk-forward alt 3PM strategies. Each test day uses a probability model fitted on earlier days only (>= 6 slates).
Models (logistic, y = threes >= rung):
  A  sim only (the live rule: EV >= 5% on the raw sim)
  B  main-line fair (offset), calibrated: y ~ logit(mfair) + rung terms
  C  B + alt market leave-one-out consensus + the sim gap
Bets: offer EV at its own price >= thr, best book per player-rung, optionally one rung per player.
Close EV = EV of the bet price if the CLOSING fair is the truth (calibrated closing main fair + closing alt consensus,
fitted on all days: a measuring stick, far less noisy than wins/losses)."""
from pathlib import Path
import numpy as np, pandas as pd
from lr import logit_fit
from scipy.special import logit, expit
pd.set_option("display.width", 250); pd.set_option("display.max_columns", 30)
HERE = Path(__file__).parent
cl = lambda v: logit(np.clip(np.asarray(v, float), 0.005, 0.995))
O = pd.read_parquet(HERE / "offers.parquet")
O = O[O.mfair.notna() & O.cons.notna()].reset_index(drop=True)
O["l_mf"] = cl(O.mfair); O["l_cons"] = cl(O.cons); O["l_sim"] = cl(O.sim); O["l_imp"] = cl(O.imp)
O["r"] = O.rung.clip(upper=7)
for k in range(2, 8): O[f"r{k}"] = (O.r == k).astype(float)
O["sgap"] = O.l_sim - O.l_mf
O["agap"] = O.l_cons - O.l_mf
O["move"] = np.where(O.open_price.notna(), cl(O.imp) - cl(np.where(O.open_price < 0, -O.open_price / (100 - O.open_price), 100 / (O.open_price + 100))), 0)
dates = sorted(O.game_date.unique()); TEST0 = dates[6]
PK = ["game_id", "player_key", "rung"]
U = O.drop_duplicates(PK)            # one fit row per player-rung (features are per player-rung except price)
RUNGS = [f"r{k}" for k in range(2, 8)]

def fit(tr, cols):
    return logit_fit(tr.y, tr[cols], l2=1.0)

def pred(m, te, cols):
    return pd.Series(m.predict(te[cols]), index=te.index)

# closing measuring stick
Oc = O[O.mfair_c.notna() & O.cons_c.notna()].copy()
Oc["l_mfc"] = cl(Oc.mfair_c); Oc["l_cc"] = cl(Oc.cons_c)
Uc = Oc.drop_duplicates(PK)
ccols = ["l_mfc"] + RUNGS
mc = fit(Uc, ccols)
O["p_close"] = np.nan
O.loc[Oc.index, "p_close"] = pred(mc, Oc, ccols).to_numpy()
print("closing stick coefs", mc.params.round(3).to_dict())

MODELS = {"B": ["l_mf"] + RUNGS, "C": ["l_mf", "agap", "sgap"] + RUNGS, "C2": ["l_mf", "agap", "sgap", "move"] + RUNGS}
for name, cols in MODELS.items():
    O[f"p_{name}"] = np.nan
    for d in dates[6:]:
        tr = U[U.game_date < d]; te = O.game_date == d
        m = fit(tr, cols)
        O.loc[te, f"p_{name}"] = pred(m, O[te], cols).to_numpy()
    print(name, "full-fit coefs", fit(U, cols).params.round(3).to_dict())
O["p_A"] = O.sim

def bets(p, thr, one_per_player=False, filt=None):
    x = O[O.game_date >= TEST0].copy(); x["p"] = p[x.index]
    x["ev"] = x.p * (1 + x.pay) - 1
    if filt is not None: x = x[filt(x)]
    x = x[x.ev >= thr].sort_values("ev", ascending=False).drop_duplicates(PK)
    if one_per_player: x = x.drop_duplicates(["game_id", "player_key"])
    return x

def grade(x, lab):
    if not len(x): return {"rule": lab, "bets": 0}
    ce = x.p_close * (1 + x.pay) - 1
    c = x.imp_c - x.imp
    se = x.profit.std() / np.sqrt(len(x))
    dd = x.groupby("game_date").apply(lambda g: (g.p_close * (1 + g.pay) - 1).mean())
    return {"rule": lab, "bets": len(x), "/day": round(len(x) / x.game_date.nunique(), 1), "hit%": round(100 * x.y.mean(), 1),
            "model P%": round(100 * x.p.mean(), 1), "median price": int(x.price.median()), "units": round(x.profit.sum(), 1),
            "ROI%": round(100 * x.profit.mean(), 1), "se%": round(100 * se, 1), "close EV%": round(100 * ce.mean(), 2),
            "+cEV days": f"{(dd > 0).sum()}/{len(dd)}", "moved our way%": round(100 * (c > 0).sum() / max(1, (c != 0).sum()), 1)}

def table(rows): print(pd.DataFrame(rows).to_string(index=False))

if __name__ == "__main__":
    rows = []
    allb = O[O.game_date >= TEST0].sort_values("price", ascending=False).drop_duplicates(PK).assign(p=lambda x: x.mfair)
    for k, g in allb.groupby("r"):
        rows.append(grade(g, f"every {k}+ at best price"))
    rows.append(grade(allb, "every rung at best price"))
    for thr in (0.05, 0.10):
        rows.append(grade(bets(O.p_A, thr), f"A sim (live rule) EV>={thr:.0%}"))
    for name in MODELS:
        for thr in (0.0, 0.03, 0.05, 0.10):
            rows.append(grade(bets(O[f"p_{name}"], thr), f"{name} EV>={thr:.0%}"))
    table(rows)
    O.to_parquet(HERE / "scored.parquet")
