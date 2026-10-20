"""Milestone 8: Monte Carlo simulation (nbaprops/simulate.py) and calibration report on the test seasons.

    python -m scripts.simulate_m8 [--draws 10000]          (phase2 venv: lightgbm)

Champion inputs: Milestone 6 minutes quantiles (q10/q50/q90; tests walk-forward from
data/processed/minutes_walkforward.parquet, 2022-23 from models fit on 2021-22) x tuned structural rates.
Graded like run_baseline (min >= 1, earlier game that season, DQ out): distributions are conditional on playing
(props on a player who does not play are void).

Fitted on 2022-23 only (method of moments with ACTUAL minutes, so minutes uncertainty stays in the minutes draw):
  sigma_game      SD of log(actual game possessions / expected poss_game)
  b_c             player-factor loadings: rank-1 fit of the within-player residual cross-moments of the 9 volume
                  components, log(1 + E[e_i e_j] / E[mu_i mu_j]) - sigma_game^2 = b_i b_j
  theta_c         NB dispersion per component and projected-minutes role: E[e^2 - mu] / E[mu^2]
                  = (1 + 1/theta) exp(b^2 + sigma_game^2) - 1  (theta = inf if not overdispersed)
  kappa           beta concentration of the make percentages: E[e^2 - a p q] = E[a (a - 1) p q] / (kappa + 1)
Variant chosen on validation (fit 2022-23 before Feb 1, scored on 2022-23 from Feb 1, mean CRPS of the 7 stats):
  group dispersion, or per-player dispersion (point-in-time ratio of his past excess variance to the group's,
  decayed h = 40 games, shrunk to 1 with 20 pseudo-games).
Interval recalibration, walk-forward with a 1-day embargo, trailing window = the 60 most recent game dates:
  minutes   split conformal on the M6 quantiles, always on (fixes the M6 80% coverage gap): c_lo / c_hi so that 10% of
            the window's actual minutes fall below q50 - c_lo (q50 - q10) and 10% above q50 + c_hi (q90 - q50)
  stats     quantile recalibration (PIT mapping) when the window's 80% coverage is off by more than 3 pp (spec 6.4)
Metrics per stat and season: CRPS, pinball (tau .1 .25 .5 .75 .9), 50/80% coverage and PIT histograms from the
randomized PIT (discrete stats), bias of the mean, MAE of the median, reliability / Brier of P(stat >= line).
Comparator: naive Poisson (point minutes, Poisson counts, fixed percentages).
Writes reports/m8_simulation.md, reports/m8_calibration.csv, reference/sim_params.json.
"""
from __future__ import annotations

import argparse
import json
import logging
import time

import numpy as np
import pandas as pd

from nbaprops import simulate as sim
from scripts import minutes_model as mm
from scripts import rates_model as rm
from scripts.run_baseline import OUT, ROOT, load

log = logging.getLogger("m8")
TESTS = ["2023-24", "2024-25", "2025-26"]
VAL_SPLIT = "2023-02-01"
WINDOW, MIN_WINDOW_ROWS, RECAL_PP = 60, 2000, 0.03
TAUS = (0.1, 0.25, 0.5, 0.75, 0.9)
KNOTS = np.linspace(0, 1, 21)
CORE = ["pts", "reb", "ast", "fg3m", "stl", "blk", "tov"]
LINES = {"pts": [10, 15, 20, 25, 30], "reb": [4, 6, 8, 10, 12], "ast": [2, 4, 6, 8, 10], "fg3m": [1, 2, 3, 4],
         "stl": [1, 2], "blk": [1, 2], "tov": [1, 2, 3, 4], "pra": [15, 20, 25, 30, 35, 40], "pr": [15, 20, 25, 30],
         "pa": [15, 20, 25, 30], "ra": [5, 8, 10, 12]}
LABEL = {"min": "MIN", "pts": "PTS", "reb": "REB", "ast": "AST", "fg3m": "3PM", "stl": "STL", "blk": "BLK",
         "tov": "TOV", "pra": "PRA", "pr": "P+R", "pa": "P+A", "ra": "R+A"}
BUCKETS = [("< 15", 0, 15), ("15-24", 15, 24), ("24-32", 24, 32), ("32+", 32, 99), ("24+", 24, 99)]


# ------------------------------------------------------------------ data
def frame() -> pd.DataFrame:
    d, _ = rm.cached_build()
    meta = json.loads((ROOT / "reference" / "minutes_model.json").read_text())
    feats = meta["features"]
    tr = d[mm.train_rows(d) & (d["season"] == "2021-22")]
    va = d["season"] == "2022-23"
    for q in mm.QUANTS:                                      # 2022-23 M6 quantiles from models fit on 2021-22
        d.loc[va, f"q{int(q * 100)}"] = mm.fit_q(tr, tr["min"], feats, q, meta["rounds"]).predict(d.loc[va, feats])
    wf = pd.read_parquet(OUT / "minutes_walkforward.parquet")[["game_id", "player_key", "m6_min", "m6_q10", "m6_q90"]]
    d = d.merge(wf, on=["game_id", "player_key"], how="left")
    t = d["season"].isin(TESTS)
    d.loc[t, "q10"], d.loc[t, "q50"], d.loc[t, "q90"] = d.loc[t, "m6_q10"], d.loc[t, "m6_min"], d.loc[t, "m6_q90"]
    tg = load("team_games")[["game_id", "team", "game_poss"]]
    d = d.merge(tg, on=["game_id", "team"], how="left")
    for c in ("fg2_pct", "fg3_pct", "ft_pct"):
        d[f"p_{c}"] = d[f"proj_{c}"]
    act = {"min": d["min"], "pts": 2 * d["act_fg2m"] + 3 * d["act_fg3m"] + d["act_ftm"], "reb": d["act_oreb"] + d["act_dreb"],
           "ast": d["act_ast"], "fg3m": d["act_fg3m"], "stl": d["act_stl"], "blk": d["act_blk"], "tov": d["act_tov"]}
    for k, v in act.items():
        d[f"y_{k}"] = v
    d["y_pra"], d["y_pr"] = d["y_pts"] + d["y_reb"] + d["y_ast"], d["y_pts"] + d["y_reb"]
    d["y_pa"], d["y_ra"] = d["y_pts"] + d["y_ast"], d["y_reb"] + d["y_ast"]
    d["date"] = pd.to_datetime(d["game_date"]).dt.strftime("%Y-%m-%d")
    return d


# ------------------------------------------------------------------ fitting (method of moments, actual minutes)
def fit_params(x: pd.DataFrame, curve: list, sigma_margin: float) -> dict:
    g = x.drop_duplicates(["game_id", "team"])
    r = np.log(g["game_poss"] / g["poss_game"]).replace([np.inf, -np.inf], np.nan).dropna()
    sg2 = float(r.var())
    m = x["min"].to_numpy(float)
    mu = {c: np.nan_to_num(x[f"r_{c}"].to_numpy(float)) * m for c in sim.VOL}
    e = {c: x[f"act_{c}"].to_numpy(float) - mu[c] for c in sim.VOL}
    T = np.zeros((len(sim.VOL), len(sim.VOL)))
    for i, a in enumerate(sim.VOL):
        for j, b in enumerate(sim.VOL):
            if i != j:
                T[i, j] = np.log(1 + np.sum(e[a] * e[b]) / np.sum(mu[a] * mu[b])) - sg2
    b = np.full(len(sim.VOL), 0.2)
    for _ in range(200):                                       # rank-1 least squares, off-diagonal only
        for i in range(len(b)):
            o = np.arange(len(b)) != i
            b[i] = np.sum(T[i, o] * b[o]) / np.sum(b[o] ** 2)
    role = sim.theta_index(x["proj_min"].to_numpy(float))
    inv_theta = {}
    for i, c in enumerate(sim.VOL):
        vals = []
        for k in range(len(sim.THETA_ROLES) - 1):
            s = role == k
            v = np.sum(e[c][s] ** 2 - mu[c][s]) / np.sum(mu[c][s] ** 2)
            vals.append(float(max((1 + v) / np.exp(b[i] ** 2 + sg2) - 1, 0.0)))
        inv_theta[c] = vals
    kappa = {}
    for k, (att, pc) in sim.PCT.items():
        a, p = x[f"act_{att}"].to_numpy(float), np.clip(np.nan_to_num(x[f"p_{pc}"].to_numpy(float)), 1e-4, 1 - 1e-4)
        ee = x[f"act_{k}"].to_numpy(float) - a * p
        num, den = np.sum(ee ** 2 - a * p * (1 - p)), np.sum(a * (a - 1) * p * (1 - p))
        kappa[k] = float(den / num - 1) if num > 0 else float("inf")
    return {"sigma_game": float(np.sqrt(sg2)), "sigma_margin": sigma_margin, "curve": curve,
            "b": dict(zip(sim.VOL, map(float, b))), "inv_theta": inv_theta, "kappa": kappa}


def player_dispersion(d: pd.DataFrame, params: dict) -> pd.DataFrame:
    """Point-in-time per-player dispersion (nbaprops.simulate.player_dispersion, shared with live runs)."""
    return sim.player_dispersion(d.assign(ok=(d["played"] & (d["min"] >= 1) & ~d["dq"])), params)


# ------------------------------------------------------------------ recalibration windows
def window_ids(dates: np.ndarray) -> dict[str, np.ndarray]:
    """date -> the WINDOW most recent game dates strictly before it."""
    u = np.unique(dates)
    return {dd: u[max(0, i - WINDOW):i] for i, dd in enumerate(u)}


def minutes_conformal(x: pd.DataFrame) -> tuple[np.ndarray, np.ndarray, dict]:
    """Per row c_lo / c_hi from the trailing window (graded rows of earlier dates); 1 when the window is short."""
    q50, a = x["q50"].to_numpy(float), x["min"].to_numpy(float)
    ul = (a - q50) / np.maximum(q50 - x["q10"].to_numpy(float), 0.5)
    uh = (a - q50) / np.maximum(x["q90"].to_numpy(float) - q50, 0.5)
    dates = x["date"].to_numpy()
    lo, hi = np.ones(len(x)), np.ones(len(x))
    last = {}
    for dd, win in window_ids(dates).items():
        w = np.isin(dates, win)
        if w.sum() >= MIN_WINDOW_ROWS:
            last = {"c_lo": float(-np.quantile(ul[w], 0.1)), "c_hi": float(np.quantile(uh[w], 0.9)), "through": str(win[-1])}
            r = dates == dd
            lo[r], hi[r] = last["c_lo"], last["c_hi"]
    return lo, hi, last


# ------------------------------------------------------------------ simulation -> CDF grids
def run_sim(x: pd.DataFrame, params: dict, n: int, seed: int, c_lo, c_hi, naive: bool = False) -> dict[str, np.ndarray]:
    inp = sim.prepare(x, params, c_lo, c_hi)
    if naive:
        inp["sd_lo"][:] = 0; inp["sd_hi"][:] = 0; inp["table"] = inp["table"] * 0; inp["ef"][:] = 0
    cdf = {s: np.zeros((len(x), g + 1), np.uint16) for s, g in sim.GRID.items()}
    games = x["game_id"].to_numpy()
    starts = np.flatnonzero(np.r_[True, games[1:] != games[:-1]])
    batch = max(1, int(4_000_000 // n))                       # ~rows per batch
    rng = np.random.default_rng(seed)
    i = 0
    while i < len(x):
        k = np.searchsorted(starts, min(i + batch, len(x)))          # end on a game boundary
        j = starts[k] if k < len(starts) else len(x)
        rows = np.arange(i, j)
        dr = sim.draws(inp, params, n, rng, rows)
        for s, g in sim.GRID.items():
            cdf[s][rows] = np.rint(sim.cdf_grid(dr[s], g) * 65535).astype(np.uint16)
        i = j
    return cdf


def naive_params(p: dict) -> dict:
    return {**p, "sigma_game": 0.0, "b": {c: 0.0 for c in sim.VOL}, "inv_theta": {c: [0.0] * 4 for c in sim.VOL},
            "kappa": {k: float("inf") for k in sim.PCT}}


# ------------------------------------------------------------------ metrics
def cdf_at(F: np.ndarray, y: np.ndarray) -> tuple[np.ndarray, np.ndarray]:
    """F(y - 1), F(y) for integer y (clipped to the grid)."""
    g = F.shape[1] - 1
    yi = np.clip(y.astype(int), 0, g)
    r = np.arange(len(y))
    lo = np.where(yi > 0, F[r, np.maximum(yi - 1, 0)], 0.0)
    return lo, F[r, yi]


def recal_map(u: np.ndarray) -> np.ndarray:
    """Quantile recalibration: R(p) = share of window PITs <= p at the knots."""
    return np.searchsorted(np.sort(u), KNOTS, side="right") / len(u)


def apply_map(F: np.ndarray, Rk: np.ndarray) -> np.ndarray:
    return np.interp(F, KNOTS, Rk)


def metrics(F: np.ndarray, y: np.ndarray, uniform: np.ndarray) -> dict[str, np.ndarray]:
    """Per row: CRPS, pinball by tau, randomized PIT, mean, median."""
    g = F.shape[1] - 1
    grid = np.arange(g + 1)
    ind = (y[:, None] <= grid[None, :]).astype(np.float32)
    crps = np.sum((F - ind) ** 2, axis=1)
    lo, hi = cdf_at(F, y)
    pit = lo + uniform * (hi - lo)
    out = {"crps": crps, "pit": pit, "mean": np.sum(1 - F[:, :-1], axis=1)}
    for t in TAUS:
        q = np.argmax(F >= t - 1e-9, axis=1).astype(float)
        out[f"pin_{t}"] = np.where(y < q, (1 - t) * (q - y), t * (y - q))
        if t == 0.5:
            out["median"] = q
    return out


def evaluate(d: pd.DataFrame, cdf: dict, recal: dict | None, seed: int = 11) -> tuple[pd.DataFrame, dict]:
    """Row-level metrics per stat; recal: stat -> per-row knot maps (None = raw). Returns (rows, P(>= line))."""
    rng = np.random.default_rng(seed)
    rows, probs = {}, {}
    for s in sim.STATS:
        F = cdf[s].astype(np.float32) / 65535
        if recal is not None and s in recal:
            F = recal[s](F)
        y = d[f"y_{s}"].to_numpy(float)
        m = metrics(F, y, rng.random(len(y)))
        rows[s] = m
        if s in LINES:
            probs[s] = {t: 1 - (F[:, t - 1] if t > 0 else 0) for t in LINES[s]}
    return rows, probs


def recalibrators(d: pd.DataFrame, raw_pit: dict, pp: float = RECAL_PP) -> tuple[dict, dict]:
    """Walk-forward PIT mapping per stat: for each date, the trailing window's raw PITs; applied only when that
    window's 80% coverage is off by more than pp (0 = always). Returns stat -> function(F) and stat -> rows applied."""
    dates = d["date"].to_numpy()
    wins = window_ids(dates)
    pos = {dd: np.flatnonzero(dates == dd) for dd in wins}
    wmask = {dd: np.flatnonzero(np.isin(dates, win)) for dd, win in wins.items()}
    fns, used = {}, {}
    for s in sim.STATS:
        u = raw_pit[s]
        blocks, on = [], np.zeros(len(d), bool)
        for dd in wins:
            w = wmask[dd]
            if len(w) < MIN_WINDOW_ROWS:
                continue
            if abs(np.mean((u[w] >= 0.1) & (u[w] <= 0.9)) - 0.8) > pp:
                blocks.append((pos[dd], recal_map(u[w])))
                on[pos[dd]] = True

        def fn(F, blocks=blocks):
            F = F.copy()
            for r, Rk in blocks:
                F[r] = np.interp(F[r], KNOTS, Rk)
            return F
        fns[s], used[s] = fn, on
    return fns, used


# ------------------------------------------------------------------ main
def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--draws", type=int, default=10000)
    args = ap.parse_args()
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")
    n = args.draws
    mmeta = json.loads((ROOT / "reference" / "minutes_model.json").read_text())
    curve, sigma_m = mmeta["curve"], float(mmeta["sigma"])
    d = frame()
    g = d[mm.graded(d) & d["season"].isin(["2022-23"] + TESTS) & d["q50"].notna()].copy()
    g = g.sort_values(["tip_utc", "game_id", "team", "player_key"]).reset_index(drop=True)
    fit_rows = d[mm.graded(d) & (d["season"] == "2022-23")]
    log.info("graded rows %d", len(g))

    # ---- validation: fit 2022-23 before VAL_SPLIT, score from VAL_SPLIT (variant choice only)
    pv = fit_params(fit_rows[fit_rows["game_date"].astype(str) < VAL_SPLIT], curve, sigma_m)
    v = g[(g["season"] == "2022-23")]
    lo, hi, _ = minutes_conformal(v)
    vmask = (v["date"] >= VAL_SPLIT).to_numpy()
    disp_v = player_dispersion(d, pv)
    log.info("per-player dispersion done")
    val, vcdf = {}, {}
    for name, extra in (("group dispersion", None), ("per-player dispersion", disp_v)):
        x = v if extra is None else v.merge(d[["game_id", "player_key"]].join(extra), on=["game_id", "player_key"], how="left")
        vcdf[name] = run_sim(x, pv, min(n, 4000), 1, lo, hi)
        rows, _ = evaluate(x, vcdf[name], None)
        val[name] = {s: float(np.mean(rows[s]["crps"][vmask])) for s in sim.STATS}
        log.info("validation %s: %s", name, {k: round(x_, 4) for k, x_ in val[name].items()})
    base = val["group dispersion"]
    rel = {k: np.mean([val[k][s] / base[s] for s in CORE]) for k in val}
    variant = min(rel, key=rel.get)
    log.info("variant %s (%s)", variant, rel)
    # recalibration trigger (validation): spec rule (window 80% coverage off by > 3 pp) vs always on;
    # chosen by the mean |coverage - target| at 50% and 80% over every stat, scored from VAL_SPLIT
    vx = v if variant == "group dispersion" else v.merge(d[["game_id", "player_key"]].join(disp_v), on=["game_id", "player_key"], how="left")
    vraw, _ = evaluate(vx, vcdf[variant], None)
    trig = {}
    for pp in (RECAL_PP, 0.0):
        fns_v, _ = recalibrators(v, {s: vraw[s]["pit"] for s in sim.STATS}, pp)
        rr, _ = evaluate(vx, vcdf[variant], fns_v)
        err = [abs(np.mean((rr[s]["pit"][vmask] >= lo_) & (rr[s]["pit"][vmask] <= hi_)) - tgt)
               for s in sim.STATS for lo_, hi_, tgt in ((0.25, 0.75, 0.5), (0.1, 0.9, 0.8))]
        trig[pp] = {"cov_err": float(np.mean(err)), "crps": float(np.mean([rr[s]["crps"][vmask].mean() / base[s] for s in CORE]))}
    recal_pp = min(trig, key=lambda k: (round(trig[k]["cov_err"], 5), -k))
    log.info("recalibration trigger %s (%s)", recal_pp, trig)
    del vcdf

    # ---- tests: params fit on all of 2022-23
    pt = fit_params(fit_rows, curve, sigma_m)
    if variant == "per-player dispersion":
        g = g.merge(d[["game_id", "player_key"]].join(player_dispersion(d, pt)), on=["game_id", "player_key"], how="left")
    lo, hi, last_c = minutes_conformal(g)
    t0 = time.time()
    cdf = run_sim(g, pt, n, 2, lo, hi)
    t_sim = time.time() - t0
    log.info("simulated %d rows x %d draws in %.0fs", len(g), n, t_sim)
    cdf_unrecal = run_sim(g, pt, min(n, 2000), 4, np.ones(len(g)), np.ones(len(g)))
    cdf_naive = run_sim(g, naive_params(pt), min(n, 2000), 3, np.ones(len(g)), np.ones(len(g)), naive=True)
    raw_rows, raw_probs = evaluate(g, cdf, None)
    raw_pit = {s: raw_rows[s]["pit"] for s in sim.STATS}
    fns, used = recalibrators(g, raw_pit, recal_pp)
    last_win = np.isin(g["date"].to_numpy(), np.unique(g["date"].to_numpy())[-WINDOW:])   # live starting maps
    recal_last = {"through": str(g["date"].max()), "knots": KNOTS.tolist(),
                  "maps": {s: recal_map(raw_pit[s][last_win]).tolist() for s in sim.STATS}}
    rec_rows, rec_probs = evaluate(g, cdf, fns)
    nai_rows, _ = evaluate(g, cdf_naive, None)
    noc_rows = evaluate(g, cdf_unrecal, None)[0]

    # ---- tables
    seasons = g["season"].to_numpy()
    q50 = g["q50"].to_numpy()
    recs = []
    for s in sim.STATS:
        y = g[f"y_{s}"].to_numpy(float)
        for season in ["2022-23"] + TESTS:
            for bname, blo, bhi in [("all", None, None)] + BUCKETS:
                msk = (seasons == season) & (np.ones(len(g), bool) if blo is None else (q50 >= blo) & (q50 < bhi))
                if not msk.any():
                    continue
                for meth, rr in (("simulation", raw_rows), ("simulation + recalibration", rec_rows),
                                 ("no minutes conformal", noc_rows), ("naive Poisson", nai_rows)):
                    m = rr[s]
                    pit = m["pit"][msk]
                    recs.append({"stat": s, "season": season, "bucket": bname, "method": meth, "n": int(msk.sum()),
                                 "crps": float(m["crps"][msk].mean()),
                                 "pinball": float(np.mean([m[f"pin_{t}"][msk].mean() for t in TAUS])),
                                 **{f"pin_{t}": float(m[f"pin_{t}"][msk].mean()) for t in TAUS},
                                 "cov50": float(np.mean((pit >= 0.25) & (pit <= 0.75))),
                                 "cov80": float(np.mean((pit >= 0.1) & (pit <= 0.9))),
                                 "bias": float(np.mean(m["mean"][msk] - y[msk])),
                                 "mae_median": float(np.mean(np.abs(m["median"][msk] - y[msk]))),
                                 **{f"pit{k}": float(np.mean((pit >= k / 10) & (pit < (k + 1) / 10 + (k == 9)))) for k in range(10)},
                                 "recal_share": float(used[s][msk].mean()) if meth.endswith("recalibration") else np.nan})
    t = pd.DataFrame(recs)
    rel_rows = []
    for meth, probs in (("simulation", raw_probs), ("simulation + recalibration", rec_probs)):
        for s, lines in probs.items():
            y = g[f"y_{s}"].to_numpy(float)
            for line, p in lines.items():
                for season in TESTS:
                    msk = seasons == season
                    pp, oo = p[msk], (y[msk] >= line).astype(float)
                    bins = np.clip((pp * 10).astype(int), 0, 9)
                    cnt = np.bincount(bins, minlength=10)
                    pm = np.bincount(bins, pp, minlength=10) / np.maximum(cnt, 1)
                    om = np.bincount(bins, oo, minlength=10) / np.maximum(cnt, 1)
                    rel_rows.append({"method": meth, "stat": s, "line": line, "season": season, "n": int(msk.sum()),
                                     "brier": float(np.mean((pp - oo) ** 2)), "base_rate": float(oo.mean()),
                                     "brier_clim": float(oo.mean() * (1 - oo.mean())),
                                     "ece": float(np.sum(cnt * np.abs(pm - om)) / cnt.sum()),
                                     **{f"p{k}": float(pm[k]) for k in range(10)}, **{f"o{k}": float(om[k]) for k in range(10)},
                                     **{f"n{k}": int(cnt[k]) for k in range(10)}})
    rt = pd.DataFrame(rel_rows)
    t.to_csv(ROOT / "reports" / "m8_calibration.csv", index=False)
    rt.to_csv(ROOT / "reports" / "m8_reliability.csv", index=False)
    (ROOT / "reference" / "sim_params.json").write_text(json.dumps({
        "variant": variant, "params": pt, "draws": n, "minutes_conformal_last": last_c, "recal_last": recal_last,
        "window_game_dates": WINDOW,
        "recal_pp": recal_pp, "recal_validation": {str(k): v_ for k, v_ in trig.items()}, "fit": "2022-23 (method of moments, actual minutes)"}, indent=1, default=float))
    report(t, rt, val, rel, variant, pt, last_c, n, len(g), t_sim, trig, recal_pp)


def report(t, rt, val, rel, variant, pt, last_c, n, nrows, t_sim, trig, recal_pp) -> None:
    S = sim.STATS
    md = ["# Milestone 8: Monte Carlo simulation and calibration", "",
          f"Champion inputs: M6 minutes quantiles x tuned structural rates. {n:,} draws per player-game; graded player-games "
          "(min >= 1, earlier game that season, DQ out), so every distribution is conditional on playing. Coverage and "
          "PIT use the randomized PIT (discrete stats). Recalibration is walk-forward (trailing 60 game dates, 1-day "
          f"embargo). Backtest: {nrows:,} player-games simulated in {t_sim / 60:.1f} min.", "",
          "## Fitted parameters (2022-23)", "",
          f"- margin SD {pt['sigma_margin']:g} (user), game pace factor SD {pt['sigma_game']:.3f}",
          "- player-factor loadings b: " + ", ".join(f"{c} {v:.3f}" for c, v in pt["b"].items()),
          "- 1/theta by projected minutes (<15 / 15-24 / 24-32 / 32+): " + "; ".join(
              f"{c} " + "/".join(f"{x:.3f}" for x in v) for c, v in pt["inv_theta"].items()),
          "- make-% beta concentration kappa: " + ", ".join(f"{k} {v:.0f}" for k, v in pt["kappa"].items()),
          f"- latest minutes conformal factors: c_lo {last_c.get('c_lo', 1):.3f}, c_hi {last_c.get('c_hi', 1):.3f} "
          f"(window through {last_c.get('through', '-')})", "",
          "## Validation (2022-23 from Feb 1; fit before): dispersion variant", "",
          "| variant | " + " | ".join(LABEL[s] for s in S) + " | mean CRPS ratio (7 stats) |", "|---|" + "---|" * (len(S) + 1)]
    for k, v in val.items():
        md.append(f"| {k}{' **(chosen)**' if k == variant else ''} | " + " | ".join(f"{v[s]:.3f}" for s in S) + f" | {rel[k]:.4f} |")
    md += ["", "**Recalibration trigger (validation, same split):** mean |coverage - target| over every stat at 50% and 80%", "",
           "| trigger | mean coverage error | CRPS ratio (7 stats) |", "|---|---|---|"]
    for k, v in trig.items():
        nm = "spec: window 80% coverage off by > 3 pp" if k > 0 else "always on"
        md.append(f"| {nm}{' **(chosen)**' if k == recal_pp else ''} | {v['cov_err'] * 100:.2f} pp | {v['crps']:.4f} |")
    for season in TESTS:
        z = t[(t["season"] == season) & (t["bucket"] == "all")]
        md += ["", f"## {season} (test), all graded player-games", "",
               "| stat | method | CRPS | pinball | 50% cov | 80% cov | bias | MAE (median) | recal on |", "|---|---|---|---|---|---|---|---|---|"]
        for s in S:
            for r in z[z["stat"] == s].itertuples(index=False):
                flag = lambda c, tgt: f"**{c:.1%}**" if abs(c - tgt) > 0.02 else f"{c:.1%}"
                md.append(f"| {LABEL[s]} | {r.method} | {r.crps:.3f} | {r.pinball:.3f} | {flag(r.cov50, .5)} | "
                          f"{flag(r.cov80, .8)} | {r.bias:+.3f} | {r.mae_median:.3f} | "
                          + (f"{r.recal_share:.0%}" if pd.notna(r.recal_share) else "") + " |")
    md += ["", "Bold coverage = outside the 2 pp target.", "", "## Coverage check (simulation + recalibration, all test seasons)", "",
           "| stat | " + " | ".join(f"{s} 50% / 80%" for s in TESTS) + " | all within 2 pp |", "|---|" + "---|" * (len(TESTS) + 1)]
    z = t[(t["bucket"] == "all") & (t["method"] == "simulation + recalibration")]
    for s in S:
        zz = z[(z["stat"] == s)].set_index("season")
        ok = all(abs(zz.loc[x, "cov50"] - .5) <= .02 and abs(zz.loc[x, "cov80"] - .8) <= .02 for x in TESTS)
        md.append(f"| {LABEL[s]} | " + " | ".join(f"{zz.loc[x, 'cov50']:.1%} / {zz.loc[x, 'cov80']:.1%}" for x in TESTS)
                  + f" | {'yes' if ok else '**no**'} |")
    md += ["", "## PIT histograms (simulation + recalibration, 2023-26 pooled; share per decile, uniform = 10%)", "",
           "| stat | " + " | ".join(f"{k / 10:.1f}" for k in range(10)) + " |", "|---|" + "---|" * 10]
    z = t[(t["bucket"] == "all") & (t["method"] == "simulation + recalibration") & t["season"].isin(TESTS)]
    for s in S:
        zz = z[z["stat"] == s]
        w = zz["n"] / zz["n"].sum()
        md.append(f"| {LABEL[s]} | " + " | ".join(f"{(zz[f'pit{k}'] * w).sum():.1%}" for k in range(10)) + " |")
    md += ["", "## By projected minutes (M6 median), simulation + recalibration, 2023-26 pooled: 80% coverage / CRPS", "",
           "| stat | " + " | ".join(b[0] for b in BUCKETS) + " |", "|---|" + "---|" * len(BUCKETS)]
    z = t[(t["method"] == "simulation + recalibration") & t["season"].isin(TESTS)]
    for s in ["min", "pts", "reb", "ast", "fg3m", "pra"]:
        cells = []
        for b in BUCKETS:
            zz = z[(z["stat"] == s) & (z["bucket"] == b[0])]
            w = zz["n"] / zz["n"].sum()
            cells.append(f"{(zz['cov80'] * w).sum():.1%} / {(zz['crps'] * w).sum():.3f}")
        md.append(f"| {LABEL[s]} | " + " | ".join(cells) + " |")
    md += ["", "## P(stat >= line): Brier (climatology) and ECE, simulation + recalibration", "",
           "| stat | line | " + " | ".join(f"{s} Brier / clim / ECE" for s in TESTS) + " |", "|---|---|" + "---|" * len(TESTS)]
    z = rt[rt["method"] == "simulation + recalibration"]
    for s, lines in LINES.items():
        for line in lines:
            zz = z[(z["stat"] == s) & (z["line"] == line)].set_index("season")
            md.append(f"| {LABEL[s]} | {line}+ | " + " | ".join(
                f"{zz.loc[x, 'brier']:.4f} / {zz.loc[x, 'brier_clim']:.4f} / {zz.loc[x, 'ece']:.3f}" for x in TESTS) + " |")
    md += ["", "## Reliability curves (2023-26 pooled, simulation + recalibration): mean predicted -> observed rate per decile of P", ""]
    for s, line in (("pts", 20), ("reb", 8), ("ast", 6), ("fg3m", 2), ("pra", 30), ("stl", 1), ("blk", 1), ("tov", 2)):
        zz = z[(z["stat"] == s) & (z["line"] == line)]
        cells = []
        for k in range(10):
            nk = zz[f"n{k}"].sum()
            if nk >= 50:
                cells.append(f"{(zz[f'p{k}'] * zz[f'n{k}']).sum() / nk:.2f}->{(zz[f'o{k}'] * zz[f'n{k}']).sum() / nk:.2f}")
        md.append(f"- **{LABEL[s]} >= {line}**: " + ", ".join(cells))
    (ROOT / "reports" / "m8_simulation.md").write_text("\n".join(md) + "\n", encoding="utf-8")
    print("\n".join(md))


if __name__ == "__main__":
    main()
