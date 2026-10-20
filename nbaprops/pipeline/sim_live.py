"""Live Milestone 8 distributions (NBAPROPS_SIM=on): the champion's projection rows -> nbaprops.simulate draws.

Inputs per player-game come from the stored projection (finalize output) and the Milestone 6 quantiles: median =
the final proj_min (after bench scaling; q10 / q90 scaled by the same factor), per-minute rates = proj_<c> / proj_min,
make percentages = proj makes / attempts, team spread from the line snapshot, theta role from the structural minutes.
Parameters: reference/sim_params.json (scripts/simulate_m8.py). Recalibration (minutes conformal factors + per-stat PIT
maps, always on as chosen on 2022-23): the latest live window from the sim_recal table, else the backtest's last
window. Stored in projection_dists (sql/008): quantiles, means and the survival window per stat, from which the
v_prop_probs view gives P(over) / P(under) / P(push) for every collected prop line.
"""
from __future__ import annotations

import json
import time
from pathlib import Path

import numpy as np
import pandas as pd

from nbaprops import simulate as sim

PARAMS = Path(__file__).resolve().parents[2] / "reference" / "sim_params.json"
QS = (0.1, 0.25, 0.5, 0.75, 0.9)
SF_EDGE = 0.001       # survival window: P(X >= k) in (0.001, 0.999); outside it counts as 1 / 0


def dispersion(df: pd.DataFrame, proj: pd.DataFrame) -> pd.DataFrame:
    """inv_theta_<c> for every row when sim_params.json chose per-player dispersion (else empty): history rows of
    structural.prepare (actual counts) with the structural per-minute rates projected before each game."""
    cfg = json.loads(PARAMS.read_text())
    if cfg.get("variant") != "per-player dispersion":
        return pd.DataFrame(index=proj.index)
    pm = proj["proj_min_structural"] if "proj_min_structural" in proj else proj["proj_min"]
    x = pd.DataFrame({"player_key": proj["player_key"], "tip_utc": proj["tip_utc"], "proj_min": pm,
                      "min": pd.to_numeric(df["min"], errors="coerce"),
                      "ok": df["played"].astype(bool) & (pd.to_numeric(df["min"], errors="coerce") >= 1)
                      & ~df["dq_flag"].fillna(False).astype(bool)}, index=proj.index)
    base = proj["proj_min"].where(proj["proj_min"] > 0)        # rates: counts and minutes are rescaled together
    for c in sim.VOL:
        x[f"r_{c}"] = proj[f"proj_{c}"] / base
        x[f"act_{c}"] = pd.to_numeric(df[c], errors="coerce")
    return sim.player_dispersion(x, cfg["params"])


def inputs(out: pd.DataFrame, proj: pd.DataFrame) -> pd.DataFrame:
    p = proj.drop_duplicates(["game_id", "player_key"]).set_index(["game_id", "player_key"])
    k = list(zip(out["game_id"], out["player_key"]))
    pre = p["proj_min"].reindex(k).to_numpy(float)
    f = np.where(pre > 0, out["proj_min"].to_numpy(float) / np.where(pre > 0, pre, 1), 1.0)
    x = pd.DataFrame({"game_id": out["game_id"].to_numpy(), "is_home": out["is_home"].astype(int).to_numpy(),
                      "q50": out["proj_min"].to_numpy(float),
                      "q10": p["m6_q10"].reindex(k).to_numpy(float) * f, "q90": p["m6_q90"].reindex(k).to_numpy(float) * f,
                      "proj_min": p.get("proj_min_structural", p["proj_min"]).reindex(k).to_numpy(float)})
    for c in sim.VOL:
        if f"inv_theta_{c}" in p:
            x[f"inv_theta_{c}"] = p[f"inv_theta_{c}"].reindex(k).to_numpy(float)
    x["team_spread"] = np.where(x["is_home"] == 1, out["spread_home"], -out["spread_home"])
    m = out["proj_min"].where(out["proj_min"] > 0).to_numpy(float)
    for c in sim.VOL:
        x[f"r_{c}"] = out[f"proj_{c}"].to_numpy(float) / m
    for mk, (att, pc) in sim.PCT.items():
        a = out[f"proj_{att}"].to_numpy(float)
        x[f"p_{pc}"] = np.where(a > 0, out[f"proj_{mk}"].to_numpy(float) / np.where(a > 0, a, 1), 0.0)
    return x


def calibration(store=None) -> dict:
    """Recalibration in force: the latest live window (sim_recal table, written nightly by nbaprops/monitor.py once
    enough live game dates are graded) or the backtest's last window (sim_params.json). Keys: source, c_lo, c_hi,
    knots, maps (stat -> R(p) at the knots)."""
    cfg = json.loads(PARAMS.read_text())
    c, r = cfg.get("minutes_conformal_last", {}), cfg.get("recal_last", {})
    out = {"source": f"backtest-{r.get('through', c.get('through', '?'))}", "c_lo": c.get("c_lo", 1.0),
           "c_hi": c.get("c_hi", 1.0), "knots": r.get("knots"), "maps": r.get("maps", {})}
    if store is not None:
        try:
            live = store.read("sim_recal", "asof_date,payload")
        except Exception:  # noqa: BLE001 - table missing until sql/008 is applied
            live = pd.DataFrame()
        if len(live):
            row = live.sort_values("asof_date").iloc[-1]
            pl = json.loads(row["payload"]) if isinstance(row["payload"], str) else row["payload"]
            out = {"source": f"live-{row['asof_date']}", **{k: pl[k] for k in ("c_lo", "c_hi", "knots", "maps")}}
    return out


def recalibrate(F: np.ndarray, stat: str, cal: dict) -> np.ndarray:
    m = cal.get("maps", {}).get(stat)
    return np.interp(F, cal["knots"], m) if m is not None and cal.get("knots") else F


def summarize_cdf(d: dict[str, np.ndarray], cal: dict) -> dict[str, np.ndarray]:
    """Per row and stat, from the recalibrated CDF on the integer grid: quantiles (p10..p90), mean, survival window
    S(k) = P(X >= k) for k = lo .. lo + n - 1, where S runs from < 0.999 to > 0.001 (outside: 1 / 0)."""
    out = {}
    for s in sim.STATS:
        F = recalibrate(sim.cdf_grid(d[s], sim.GRID[s]).astype(np.float64), s, cal)
        F[:, -1] = 1.0
        out[f"q_{s}"] = np.stack([np.argmax(F >= t - 1e-9, axis=1) for t in QS], axis=1)
        out[f"mean_{s}"] = np.sum(1 - F[:, :-1], axis=1)
        S = np.hstack([np.ones((len(F), 1)), 1 - F[:, :-1]])           # S[:, k] = P(X >= k), k = 0..G
        below = S < 1 - SF_EDGE                                       # S is non-increasing in k
        lo = np.where(below.any(1), np.argmax(below, axis=1), S.shape[1])
        hi = S.shape[1] - 1 - np.argmax((S > SF_EDGE)[:, ::-1], axis=1)   # S[:, 0] = 1, so always found
        out[f"sf_{s}"] = [np.rint(S[i, lo[i]:hi[i] + 1] * 10000).astype(int) for i in range(len(S))]
        out[f"sflo_{s}"] = lo
    return out


def run(out: pd.DataFrame, proj: pd.DataFrame, n: int = 10000, seed: int = 0, cal: dict | None = None
        ) -> tuple[pd.DataFrame, float]:
    """Distribution summary per row of out (conditional on playing): one row per player-game with list columns
    q_<stat> (p10, p25, p50, p75, p90), mean_<stat>, sf_<stat>, sflo_<stat>, m6 (raw M6 q10 / q50 / q90 after the
    bench factor) and recal (calibration source); index = out's index. Also returns the seconds it took."""
    t0 = time.time()
    cfg = json.loads(PARAMS.read_text())
    params = cfg["params"]
    cal = cal or calibration()
    x = inputs(out, proj)
    ok = x["q10"].notna() & x["q90"].notna() & (x["q50"] > 0)
    xs = x[ok].reset_index(drop=True)
    inp = sim.prepare(xs, params, cal["c_lo"], cal["c_hi"])
    rng = np.random.default_rng(seed)
    frames, pos = [], []
    for g in pd.unique(inp["game"]):                 # one game per batch: teammates and opponents share its draws
        rows = np.flatnonzero(inp["game"] == g)
        sm = summarize_cdf(sim.draws(inp, params, n, rng, rows), cal)
        frames.append(pd.DataFrame({k: list(v) if not isinstance(v, list) else v for k, v in sm.items()}))
        pos.append(rows)
    s = pd.concat(frames, ignore_index=True) if frames else pd.DataFrame()
    if len(s):
        idx = np.concatenate(pos)
        s["m6"] = list(np.rint(xs[["q10", "q50", "q90"]].to_numpy(float)[idx] * 10).astype(int))
        s.index = out.index[ok.to_numpy()][idx]
        s = s.sort_index()
        s["recal"] = cal["source"]
    return s, time.time() - t0


def rows(dists: pd.DataFrame, out: pd.DataFrame, run: dict) -> pd.DataFrame:
    """projection_dists rows (sql/008): arrays in sim.STATS order; quantiles and survival as integers. Players ruled
    out (P(play) < 1%: Out on the report) are not stored (no prop line is settled on them)."""
    dists = dists[out.loc[dists.index, "p_play"].to_numpy(float) >= 0.01]
    o = out.loc[dists.index]
    sf = [np.concatenate([dists.at[i, f"sf_{s}"] for s in sim.STATS]) for i in dists.index]
    return pd.DataFrame({
        "run_id": run["run_id"], "game_id": o["game_id"].to_numpy(), "player_key": o["player_key"].to_numpy(),
        "q": [[int(v) for s in sim.STATS for v in dists.at[i, f"q_{s}"]] for i in dists.index],
        "mean_x10": [[int(round(float(dists.at[i, f"mean_{s}"]) * 10)) for s in sim.STATS] for i in dists.index],
        "sf_lo": [[int(dists.at[i, f"sflo_{s}"]) for s in sim.STATS] for i in dists.index],
        "sf_n": [[len(dists.at[i, f"sf_{s}"]) for s in sim.STATS] for i in dists.index],
        "sf_off": [np.concatenate([[0], np.cumsum([len(dists.at[i, f"sf_{s}"]) for s in sim.STATS])[:-1]]).astype(int).tolist()
                   for i in dists.index],
        "sf": [[int(v) for v in a] for a in sf],
        "m6_x10": [[int(v) for v in dists.at[i, "m6"]] for i in dists.index],
        "recal": dists["recal"].to_numpy()})
