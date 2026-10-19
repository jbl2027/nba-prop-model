"""Live Milestone 8 distributions (NBAPROPS_SIM=on): the champion's projection rows -> nbaprops.simulate draws.

Inputs per player-game come from the stored projection (finalize output) and the Milestone 6 quantiles: median =
the final proj_min (after bench scaling; q10 / q90 scaled by the same factor), per-minute rates = proj_<c> / proj_min,
make percentages = proj makes / attempts, team spread from the line snapshot, theta role from the structural minutes.
Parameters and the latest minutes conformal factors: reference/sim_params.json (scripts/simulate_m8.py).
Not stored yet (the Supabase schema for distributions comes with Milestone 10): the run summary reports the timing.
"""
from __future__ import annotations

import json
import time
from pathlib import Path

import numpy as np
import pandas as pd

from nbaprops import simulate as sim

PARAMS = Path(__file__).resolve().parents[2] / "reference" / "sim_params.json"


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


def run(out: pd.DataFrame, proj: pd.DataFrame, n: int = 10000, seed: int = 0) -> tuple[pd.DataFrame, float]:
    """Summary distributions per row of out (mean, q10..q90 of every stat | plays) and the seconds it took."""
    t0 = time.time()
    cfg = json.loads(PARAMS.read_text())
    params, c = cfg["params"], cfg.get("minutes_conformal_last", {})
    x = inputs(out, proj)
    ok = x["q10"].notna() & x["q90"].notna() & (x["q50"] > 0)
    inp = sim.prepare(x[ok].reset_index(drop=True), params, c.get("c_lo", 1.0), c.get("c_hi", 1.0))
    rng = np.random.default_rng(seed)
    frames, pos = [], []
    for g in pd.unique(inp["game"]):                 # one game per batch: teammates and opponents share its draws
        rows = np.flatnonzero(inp["game"] == g)
        frames.append(sim.summarize(sim.draws(inp, params, n, rng, rows)))
        pos.append(rows)
    s = pd.concat(frames, ignore_index=True) if frames else pd.DataFrame()
    s.index = out.index[ok.to_numpy()][np.concatenate(pos)] if pos else []
    s = s.sort_index()
    return s, time.time() - t0
