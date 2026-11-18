"""Strategy harness: probability model -> per-offer edge -> one bet per prop (best offer) -> results + closing-line EV."""
from core import *
PP_BE = 119 / 219
M = pd.read_parquet(HERE / "master.parquet")
M = M[M.act.notna() & M.sim0.notna()].reset_index(drop=True)
M["is_dfs"] = M.book.isin(DFS)
M["pay_o"] = np.where(M.is_dfs, 100 / 119, payout(M.over_price.fillna(-119)))
M["pay_u"] = np.where(M.is_dfs, 100 / 119, payout(M.under_price.fillna(-119)))
KEY = ["game_id", "player_key", "market"]

def brier(M):
    o = M[(M.result != "push") & ~M.is_dfs & M.fair_close.notna()]
    y = (o.result == "over").astype(float)
    return pd.Series({c: ((o[c] - y) ** 2).mean() for c in ["nv_o", "fair_am", "fair_close", "sim0", "sim1"]})

def bets(M, p_over, rule="edge", thr=0.05, push=None, per_player=None, filt=None, side_only=None):
    """p_over: model P(over | no push) per offer. Edge as sql/007: p(side)(1-push) - nv(side) (PP: - break-even)."""
    x = M.copy(); x["p"] = p_over
    pu = x.push0 if push is None else push
    ref_o = np.where(x.is_dfs, PP_BE, x.nv_o); ref_u = np.where(x.is_dfs, PP_BE, 1 - x.nv_o)
    if rule == "edge":
        eo = x.p * (1 - pu) - ref_o; eu = (1 - x.p) * (1 - pu) - ref_u
    else:  # EV per unit at the offer's price
        eo = x.p * (1 + x.pay_o) - 1; eu = (1 - x.p) * (1 + x.pay_u) - 1
    x["side"] = np.where(eo >= eu, "over", "under"); x["edge"] = np.maximum(eo, eu)
    x["ev"] = np.where(x.side == "over", x.p * (1 + x.pay_o) - 1, (1 - x.p) * (1 + x.pay_u) - 1)
    if side_only: x = x[x.side == side_only]
    if filt is not None: x = x[filt(x)]
    x = x[x.edge >= thr]
    x = x.sort_values(["edge", "ev"], ascending=False).drop_duplicates(KEY)
    if per_player:
        x = x.sort_values("edge", ascending=False).groupby(["game_id", "player_key"]).head(per_player)
    return x

def grade(b, label=""):
    win = (b.result == b.side); push = b.result == "push"
    pay = np.where(b.side == "over", b.pay_o, b.pay_u)
    u = np.where(push, 0, np.where(win, pay, -1.0))
    fc = np.where(b.side == "over", b.fair_close, 1 - b.fair_close)
    fa = np.where(b.side == "over", b.fair_am, 1 - b.fair_am)
    clv_ev = fc * (1 + pay) - 1
    n = len(b); dec = n - push.sum()
    return {"strategy": label, "bets": n, "per day": round(n / max(b.game_date.nunique(), 1), 1), "hit%": round(100 * win.sum() / max(dec, 1), 1),
            "units": round(u.sum(), 1), "ROI%": round(100 * u.sum() / max(n, 1), 1), "closeEV%": round(100 * np.nanmean(clv_ev), 2),
            "beat close%": round(100 * np.nanmean(fc > fa), 1), "under%": round(100 * (b.side == "under").mean(), 0),
            "se ROI": round(100 * np.std(u) / np.sqrt(max(n, 1)), 1)}

def table(rows): print(pd.DataFrame(rows).to_string(index=False))

def by_period(b, label):
    out = [grade(b, label + " | all")]
    for per, g in b.groupby("src"): out.append(grade(g, f"{label} | {per}"))
    return out

if __name__ == "__main__":
    print("Brier at offers (sportsbooks):"); print(brier(M).round(4))
    rows = []
    rows += by_period(bets(M, 0.4 * M.sim0 + 0.6 * M.nv_o * 1), "S0 live rule")
    table(rows)
