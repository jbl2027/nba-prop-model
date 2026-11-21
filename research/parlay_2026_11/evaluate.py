"""PrizePicks entries, sportsbook parlays vs straights, profit boosts. Exact enumeration over leg outcomes; bankroll
growth = Kelly-optimal E[log wealth] (the right yardstick for same-day bets that share a bankroll), plus plain EV.
Leg truth = closing sportsbook consensus (corr.py: calibrated within ~1 pp)."""
import itertools as it
from pathlib import Path
import numpy as np, pandas as pd
from scipy.optimize import minimize
HERE = Path(__file__).parent
pd.set_option("display.width", 250)

# PrizePicks standard payouts (PropLine get_dfs_payouts, 2026-11-20; varies by state / promo): {legs: {hits: multiplier}}
POWER = {2: {2: 3}, 3: {3: 5}, 4: {4: 10}, 5: {5: 20}, 6: {6: 37.5}}
FLEX = {3: {3: 2.25, 2: 1.25}, 4: {4: 5, 3: 1.5}, 5: {5: 10, 4: 2, 3: 0.4}, 6: {6: 25, 5: 2, 4: 0.4}}
dec = lambda a: 1 + (a / 100 if a > 0 else 100 / -a)

def outcomes(p, rho_pairs=None):
    """All 2^n outcomes with probabilities. rho_pairs: {(i,j): cov} adds pairwise covariance (Bahadur, 2nd order)."""
    n = len(p); p = np.asarray(p, float); res = []
    for o in it.product([0, 1], repeat=n):
        o = np.array(o); pr = np.prod(np.where(o, p, 1 - p))
        if rho_pairs:
            z = (o - p) / np.sqrt(p * (1 - p))
            pr *= 1 + sum(c / np.sqrt(p[i] * (1 - p[i]) * p[j] * (1 - p[j])) * z[i] * z[j] for (i, j), c in rho_pairs.items())
        res.append((o, pr))
    return res

def growth(bets, outs):
    """bets: list of functions o -> gross return per $1 (0 = lost). Kelly-optimal stakes, exact. -> (g, stakes, ev per $)."""
    R = np.array([[b(o) for b in bets] for o, _ in outs]); w = np.array([pr for _, pr in outs])
    k = len(bets)
    f = lambda s: -np.sum(w * np.log(np.maximum(1 + R @ s - s.sum(), 1e-12)))
    r = minimize(f, np.full(k, 0.01), bounds=[(0, 0.5)] * k, method="L-BFGS-B")
    ev = (w @ R) - 1
    return -r.fun, r.x, ev

def pp_entry(kind, n):
    tab = (POWER if kind == "power" else FLEX)[n]
    return lambda o, idx: tab.get(int(o[list(idx)].sum()), 0.0)

def section_pp():
    print("=" * 100, "\nPRIZEPICKS: EV per $1 by entry, legs at the same true win chance p (independent)\n")
    rows = []
    for p in [0.543, 0.55, 0.56, 0.57, 0.58, 0.60]:
        r = {"p": p}
        for kind, T in (("power", POWER), ("flex", FLEX)):
            for n in T:
                outs = outcomes([p] * n); e = pp_entry(kind, n)
                r[f"{kind[0].upper()}{n}"] = round(100 * (sum(pr * e(o, range(n)) for o, pr in outs) - 1), 1)
        rows.append(r)
    print(pd.DataFrame(rows).to_string(index=False), "\n(P = Power, F = Flex; % EV per entry)")
    # a day's pool: 6 picks at p = 0.57; ways to use them; Kelly growth per day (bankroll %)
    print("\nOne day, 6 PrizePicks picks at p=0.57 (our PrizePicks picks' average closing consensus): bankroll growth if staked optimally")
    p = [0.57] * 6; outs = outcomes(p)
    plans = {
        "3 x 2-pick Power": [(pp_entry("power", 2), (0, 1)), (pp_entry("power", 2), (2, 3)), (pp_entry("power", 2), (4, 5))],
        "2 x 3-pick Flex": [(pp_entry("flex", 3), (0, 1, 2)), (pp_entry("flex", 3), (3, 4, 5))],
        "2 x 3-pick Power": [(pp_entry("power", 3), (0, 1, 2)), (pp_entry("power", 3), (3, 4, 5))],
        "1 x 6-pick Flex": [(pp_entry("flex", 6), range(6))],
        "1 x 6-pick Power": [(pp_entry("power", 6), range(6))],
        "1 x 5-pick Flex (5 of 6)": [(pp_entry("flex", 5), range(5))],
        "6 x 5-pick Flex (every 5 of 6)": [(pp_entry("flex", 5), c) for c in it.combinations(range(6), 5)],
        "6-Flex + 6 x 5-Flex": [(pp_entry("flex", 6), range(6))] + [(pp_entry("flex", 5), c) for c in it.combinations(range(6), 5)],
        "15 x 2-pick Power (every pair)": [(pp_entry("power", 2), c) for c in it.combinations(range(6), 2)],
    }
    out = []
    for name, bets in plans.items():
        fs = [lambda o, e=e, i=i: e(o, i) for e, i in bets]
        g, s, ev = growth(fs, outs)
        out.append({"plan": name, "entries": len(bets), "EV per $ (avg)": round(100 * ev.mean(), 1), "Kelly stake total %": round(100 * s.sum(), 2),
                    "growth/day (bp)": round(1e4 * g, 2), "quarter-Kelly growth (bp)": round(1e4 * qk(fs, outs, s), 2)})
    print(pd.DataFrame(out).to_string(index=False))

def qk(fs, outs, s):
    R = np.array([[b(o) for b in fs] for o, _ in outs]); w = np.array([pr for _, pr in outs]); s = s / 4
    return float(np.sum(w * np.log(1 + R @ s - s.sum())))

def section_pp_corr():
    print("=" * 100, "\nPRIZEPICKS: correlation (corr.py) on a 6-pick Flex and Power at p=0.57")
    for label, cov in [("independent", 0.0), ("2 teammates' points overs (corr -0.043)", -0.043 * 0.57 * 0.43),
                       ("teammate assists + points overs (corr +0.038)", 0.038 * 0.57 * 0.43), ("same player pts & PRA (corr +0.715; not allowed on PrizePicks)", 0.715 * 0.57 * 0.43)]:
        outs = outcomes([0.57] * 6, {(0, 1): cov} if cov else None)
        r = []
        for kind, n in (("flex", 6), ("power", 6), ("power", 2)):
            idx = range(n) if n == 6 else (0, 1); o2 = outs if n == 6 else outcomes([0.57] * 2, {(0, 1): cov} if cov else None)
            r.append(f"{kind} {n}: {100 * (sum(pr * pp_entry(kind, n)(o, idx) for o, pr in o2) - 1):+.1f}%")
        print(f"  {label:62s}", " | ".join(r))

def section_pp_backtest():
    P = pd.read_parquet(HERE / "picks.parquet"); P = P[(P.book == "prizepicks") & P.result.isin(["win", "loss"])]
    print("=" * 100, f"\nPRIZEPICKS BACKTEST/LIVE 11/8-11/19 (our {len(P)} decided PrizePicks picks; small, mostly noise)")
    print(f"  hit {P.result.eq('win').mean():.3f} | consensus at flag {P.cons_flag_nv.mean():.3f} | at close {P.cons_close_nv.mean():.3f} | break-even 5-Flex 0.5425")
    rows = []
    for kind, T in (("power", POWER), ("flex", FLEX)):
        for n in T:
            tot = cnt = 0
            for d, x in P.groupby("game_date"):
                y = x.result.eq("win").to_numpy()
                for c in it.combinations(range(len(y)), n):
                    tot += (POWER if kind == "power" else FLEX)[n].get(int(y[list(c)].sum()), 0) - 1; cnt += 1
            rows.append({"entry": f"{kind} {n}", "entries (every combo)": cnt, "ROI %": round(100 * tot / cnt, 1) if cnt else None})
    print(pd.DataFrame(rows).to_string(index=False))
    # model-implied p vs consensus: which to trust
    pm = (P.ev + 1) / dec(-119)
    print(f"  model-implied p {pm.mean():.3f} (close to the consensus; hit rate a little higher)")

def section_books():
    print("=" * 100, "\nSPORTSBOOKS: 4 cross-game legs, each p=0.54 at -110 (EV +3.1%, about our sportsbook flags), one book")
    p = [0.54] * 4; outs = outcomes(p); d = dec(-110)
    st = [lambda o, i=i: d if o[i] else 0 for i in range(4)]
    par = lambda idx: (lambda o: d ** len(idx) if all(o[list(idx)]) else 0)
    plans = {"4 straights": st, "2 x 2-leg parlays": [par((0, 1)), par((2, 3))], "6 x 2-leg (round robin)": [par(c) for c in it.combinations(range(4), 2)],
             "1 x 4-leg parlay": [par(range(4))], "4 straights + 4-leg parlay": st + [par(range(4))]}
    out = []
    for name, fs in plans.items():
        g, s, ev = growth(fs, outs)
        out.append({"plan": name, "EV per $ (avg)": round(100 * ev.mean(), 1), "Kelly stake %": round(100 * s.sum(), 2), "growth (bp)": round(1e4 * g, 2)})
    print(pd.DataFrame(out).to_string(index=False))
    print("\nLine shopping inside a parlay: our straights take the best of 7 books; a parlay sits at ONE book.")

def boosted(d_total, B, p_win, stake=1.0, max_payout=None):
    profit = (d_total - 1) * (1 + B) * stake
    if max_payout is not None: profit = min(profit, max_payout - stake)
    return p_win * (stake + profit) - stake

def section_boost():
    print("=" * 100, "\nPROFIT BOOSTS: EV per $1. Legs at -110 two-way. 'fair' = no edge (p 0.50), 'ours' = p 0.54 (+3.1% straight)")
    rows = []
    for B in [0, 0.2, 0.25, 0.3, 0.5, 1.0]:
        r = {"boost": f"{int(B * 100)}%"}
        for k in [1, 2, 3, 4, 5]:
            for lab, p in (("fair", 0.5), ("ours", 0.54)):
                r[f"{k}L {lab}"] = round(100 * boosted(dec(-110) ** k, B, p ** k), 1)
        rows.append(r)
    print(pd.DataFrame(rows).to_string(index=False))
    print("\nBreak-even boost (fair legs at -110): ", {k: f"{100 * ((1 / 0.5 ** k - 1) / (dec(-110) ** k - 1) - 1):.1f}%" for k in [1, 2, 3, 4, 5]})
    print("Break-even boost (fair legs at -120): ", {k: f"{100 * ((1 / 0.5 ** k - 1) / (dec(-120) ** k - 1) - 1):.1f}%" for k in [1, 2, 3, 4, 5]})
    # Kelly stake for boosted parlays
    print("\nQuarter-Kelly stake (% bankroll) for a boosted parlay of 'our' legs (p 0.54 @ -110):")
    for B in [0.25, 0.5]:
        for k in [1, 2, 3, 4]:
            q = 0.54 ** k; b = (dec(-110) ** k - 1) * (1 + B); f = max(0, (q * b - (1 - q)) / b)
            print(f"  boost {int(B * 100)}%, {k} legs: win {q:.3f}, pays {b:+.2f}x, full Kelly {100 * f:.2f}%, quarter {25 * f:.2f}%")
    print("\nMax payout cap example: 5-leg 50% boost, $50 stake, $1,000 max payout:", round(boosted(dec(-110) ** 5, 0.5, 0.54 ** 5, 50, 1000), 2), "$ EV vs uncapped", round(boosted(dec(-110) ** 5, 0.5, 0.54 ** 5, 50), 2))

if __name__ == "__main__":
    section_pp(); section_pp_corr(); section_pp_backtest(); section_books(); section_boost()
