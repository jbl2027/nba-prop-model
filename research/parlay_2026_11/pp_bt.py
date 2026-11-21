"""PrizePicks optimizer backtest 11/8-11/19 (11/8-11/18 backtest, 11/19 live): which legs, which entries.
Legs = every PrizePicks main offer at morning flag time (edge_calc purpose 'flag', v2_elig). p = v2 edge-tier probability of
our side (model + market); fair = sportsbook consensus moved to PrizePicks' line (market only). Pushes dropped (PrizePicks
removes the pick). Entries built each day from the top legs: one per player, 2+ teams, no two teammates' points overs."""
import itertools as it
from pathlib import Path
import numpy as np, pandas as pd
from corr import props as _unused  # noqa: F401  (same folder; keeps box parsing in one place)
HERE = Path(__file__).parent
pd.set_option("display.width", 250)
POWER = {2: {2: 3}, 3: {3: 5}, 4: {4: 10}, 5: {5: 20}, 6: {6: 37.5}}
FLEX = {3: {3: 2.25, 2: 1.25}, 4: {4: 5, 3: 1.5}, 5: {5: 10, 4: 2, 3: 0.4}, 6: {6: 25, 5: 2, 4: 0.4}}

def legs():
    X = pd.read_parquet(HERE / "pp_offers.parquet")
    X = X[(X.purpose == "flag") & X.v2_elig.astype(bool) & X.v2_fair.notna()].copy()
    X = X.sort_values("run_id").drop_duplicates(["game_id", "player_key", "market"], keep="last")
    G = pd.read_parquet(HERE / "box.parquet")
    G = G[~G.did_not_play.astype(bool) & (G["min"].fillna(0) > 0) & ~G.dq_flag.fillna(False).astype(bool)].copy()
    G["reb"] = G.oreb + G.dreb
    for c, parts in {"pra": ("pts", "reb", "ast"), "pr": ("pts", "reb"), "pa": ("pts", "ast"), "ra": ("reb", "ast")}.items(): G[c] = sum(G[p] for p in parts)
    G = pd.concat([G.assign(player_key=G.nba_player_id.astype("Int64").astype(str)), G.assign(player_key="e:" + G.espn_player_id.astype(str))]).drop_duplicates(["game_id", "player_key"])
    V = G.melt(id_vars=["game_id", "player_key"], value_vars=["pts", "reb", "ast", "fg3m", "pra", "pr", "pa", "ra"], var_name="market", value_name="actual")
    X = X.merge(V, on=["game_id", "player_key", "market"], how="left")
    X["dnp"] = X.actual.isna(); X = X[~X.dnp & (X.actual != X.line)].copy()
    over = X.v2_side == "over"
    X["p"] = np.where(over, X.v2_pe, 1 - X.v2_pe); X["fair"] = np.where(over, X.v2_fair, 1 - X.v2_fair)
    X["y"] = np.where(over, X.actual > X.line, X.actual < X.line).astype(int)
    X["clean"] = (X.p_play >= 0.9) & (X.confidence != "low") & X.injury_status.isna()
    return X

def entry_ret(kind, n, y):
    return (POWER if kind == "power" else FLEX)[n].get(int(sum(y)), 0.0)

def ev_indep(kind, n, ps):
    tab = (POWER if kind == "power" else FLEX)[n]; tot = 0.0
    for o in it.product([0, 1], repeat=n):
        tot += np.prod([q if b else 1 - q for q, b in zip(ps, o)]) * tab.get(sum(o), 0.0)
    return tot - 1

def pick(day, k):
    """Greedy top-k legs by p: one per player, no two teammates' points overs, then force 2+ teams."""
    day = day.sort_values("p", ascending=False).drop_duplicates("player_key")
    out = []
    for r in day.itertuples():
        if any(o.team == r.team and o.market == "pts" and r.market == "pts" and o.v2_side == r.v2_side == "over" for o in out): continue
        out.append(r)
        if len(out) == k: break
    if len(out) == k and len({o.team for o in out}) < 2: return []
    return out if len(out) == k else []

if __name__ == "__main__":
    X = legs(); BE = 0.5425
    print(f"PrizePicks offers with a consensus, graded: {len(X)} over {X.game_date.nunique()} days\n")
    print("Leg calibration (all offers): p bucket -> hit")
    print(X.groupby(pd.cut(X.p, [0, .5, .52, .54, .55, .56, .58, .6, 1])).agg(n=("y", "size"), p=("p", "mean"), fair=("fair", "mean"), hit=("y", "mean")).round(3).to_string())
    rules = {
        "current flags (v2, EV>=3%)": X.v2_flag.astype(bool),
        "p >= 55%": X.p >= 0.55,
        "p >= 55% & books fair > 54.3% (user's idea)": (X.p >= 0.55) & (X.fair > 0.5434),
        "p >= 56%": X.p >= 0.56,
        "p >= 57%": X.p >= 0.57,
        "books fair >= 55% only (no model)": X.fair >= 0.55,
        "p >= 55% & clean (P(play) .9, not low conf, no injury tag)": (X.p >= 0.55) & X.clean,
    }
    rows = []
    for lab, m in rules.items():
        x = X[m]; dd = x.groupby("game_date").player_key.nunique()
        rows.append({"rule": lab, "legs": len(x), "players/day": round(dd.mean(), 1), "days 5+": int((dd >= 5).sum()), "days 6+": int((dd >= 6).sum()),
                     "mean p": round(x.p.mean(), 3), "fair": round(x.fair.mean(), 3), "hit": round(x.y.mean(), 3),
                     "se": round(np.sqrt(x.y.mean() * (1 - x.y.mean()) / max(len(x), 1)), 3), "hit - 54.25%": round(x.y.mean() - BE, 3)})
    print("\nLeg rules (break-even per leg on 5/6-pick Flex ~54.25%)\n", pd.DataFrame(rows).to_string(index=False))

    print("\nEntries, one set per day from the rule's top legs (realized ROI; predicted = EV from p, independent)")
    plans = [("flex", 5, "top 5"), ("flex", 6, "top 6"), ("flex", 5, "every 5 of top 6"), ("power", 5, "top 5"), ("power", 6, "top 6"),
             ("power", 2, "top 2"), ("flex", 3, "top 3")]
    res = []
    for lab in ["current flags (v2, EV>=3%)", "p >= 55%", "p >= 55% & books fair > 54.3% (user's idea)", "p >= 56%", "p >= 55% & clean (P(play) .9, not low conf, no injury tag)"]:
        x = X[rules[lab]]
        for kind, n, how in plans:
            k = 6 if how != "top 5" and how != "top 2" and how != "top 3" else n
            if how in ("top 2", "top 3"): k = n
            staked = ret = pred = 0.0; days = 0; daily = []
            for d, day in x.groupby("game_date"):
                L = pick(day, k)
                if not L: continue
                combos = list(it.combinations(L, 5)) if how == "every 5 of top 6" else [L[:n]]
                r = sum(entry_ret(kind, n, [o.y for o in c]) - 1 for c in combos)
                staked += len(combos); ret += r; pred += sum(ev_indep(kind, n, [o.p for o in c]) for c in combos); days += 1; daily.append(r / len(combos))
            if not days: continue
            res.append({"legs from": lab[:34], "entry": f"{kind} {n} ({how})", "days": days, "entries": int(staked), "ROI %": round(100 * ret / staked, 1),
                        "predicted EV %": round(100 * pred / staked, 1), "day se %": round(100 * np.std(daily) / np.sqrt(days), 1), "+ days": f"{sum(r > 0 for r in daily)}/{days}"})
    print(pd.DataFrame(res).to_string(index=False))
    X.to_parquet(HERE / "pp_legs.parquet")
