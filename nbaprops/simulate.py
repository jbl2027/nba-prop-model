"""Milestone 8: generative Monte Carlo simulation per player-game (spec Section 6), shared by the backtest
(scripts/simulate_m8.py) and live runs.

Per game, per draw k (N = 10,000 by default):
  1. availability   plays ~ Bernoulli(P(play)) (outputs are conditional on playing; P(play) is reported beside them)
  2. margin         M_team = -team_spread + s 14 z_k, s = +1 home / -1 away (one z per game: both teams share it)
  3. minutes        m = q50 + [f(role, |M|) - E f(role, |M|)] + split-normal noise from the Milestone 6 quantiles:
                    sd_lo = c_lo (q50 - q10) / 1.2816 below, sd_hi = c_hi (q90 - q50) / 1.2816 above; clipped to
                    [1, 53]. f = the fitted blowout minutes-loss curve (reference/minutes_model.json); c_lo / c_hi =
                    the conformal interval recalibration (trailing window; 1 = none), shrunk for the curve's variance
  4. latent factors game z_g ~ N(0, sigma_game^2) shifts every player's possessions in the game; player z_p ~ N(0, 1)
                    with loading b_c per volume component (shared on/off night); multiplier exp(b_c z_p + z_g - var/2)
  5. counts         FG2A FG3A FTA OREB DREB AST STL BLK TOV ~ gamma-Poisson (NB) with mean rate_c x m x multiplier and
                    dispersion theta_c (by projected-minutes role; optionally scaled per player); makes ~
                    Binomial(attempts, p), p ~ Beta(kappa p_hat, kappa (1 - p_hat)) (talent uncertainty)
  6. stats          PTS = 2 FG2M + 3 FG3M + FTM; REB, combos summed within the same draw
"""
from __future__ import annotations

import math

import numpy as np
import pandas as pd

VOL = ["fg2a", "fg3a", "fta", "oreb", "dreb", "ast", "stl", "blk", "tov"]
PCT = {"fg2m": ("fg2a", "fg2_pct"), "fg3m": ("fg3a", "fg3_pct"), "ftm": ("fta", "ft_pct")}
STATS = ["min", "pts", "reb", "ast", "fg3m", "stl", "blk", "tov", "pra", "pr", "pa", "ra"]
GRID = {"min": 60, "pts": 80, "reb": 32, "ast": 26, "fg3m": 15, "stl": 10, "blk": 12, "tov": 13, "pra": 100,
        "pr": 90, "pa": 90, "ra": 48}       # CDF support 0..G (last cell = G or more)
ROLE_BINS = [0, 15, 24, 30, 60]             # minutes_model.py (blowout curve roles)
MARGIN_BINS = [0, 5, 10, 15, 20, 25, 100]
THETA_ROLES = [0, 15, 24, 32, 99]            # dispersion by projected minutes
Z90 = 1.2815516
MIN_CLIP = (1.0, 53.0)


def curve_table(curve: list[dict]) -> np.ndarray:
    """reference/minutes_model.json curve -> [role, margin bin] mean minutes residual."""
    t = np.zeros((len(ROLE_BINS) - 1, len(MARGIN_BINS) - 1))
    roles = [str(pd.Interval(a, b, closed="left")) for a, b in zip(ROLE_BINS[:-1], ROLE_BINS[1:])]
    mbs = [str(pd.Interval(a, b, closed="left")) for a, b in zip(MARGIN_BINS[:-1], MARGIN_BINS[1:])]
    for c in curve:
        if c["role"] in roles and c["mb"] in mbs:
            t[roles.index(c["role"]), mbs.index(c["mb"])] = c["mean"]
    return t


def role_index(q50: np.ndarray) -> np.ndarray:
    return np.clip(np.digitize(q50, ROLE_BINS) - 1, 0, len(ROLE_BINS) - 2)


def blowout_moments(team_spread: np.ndarray, role: np.ndarray, table: np.ndarray, sigma: float) -> tuple[np.ndarray, np.ndarray]:
    """E and Var of f(role, |M|), M ~ N(-team_spread, sigma); no line -> mean 0."""
    mu = -np.nan_to_num(np.asarray(team_spread, float))
    cdf = lambda z: 0.5 * (1 + np.vectorize(math.erf)(z / math.sqrt(2)))
    e = np.zeros(len(mu)); e2 = np.zeros(len(mu))
    for j, (lo, hi) in enumerate(zip(MARGIN_BINS[:-1], MARGIN_BINS[1:])):
        p = (cdf((hi - mu) / sigma) - cdf((lo - mu) / sigma)) + (cdf((-lo - mu) / sigma) - cdf((-hi - mu) / sigma))
        f = table[role, j]
        e += p * f; e2 += p * f * f
    return e, np.maximum(e2 - e * e, 0.0)


def theta_index(proj_min: np.ndarray) -> np.ndarray:
    return np.clip(np.digitize(np.nan_to_num(proj_min), THETA_ROLES) - 1, 0, len(THETA_ROLES) - 2)


def prepare(x: pd.DataFrame, params: dict, c_lo: np.ndarray | float = 1.0, c_hi: np.ndarray | float = 1.0) -> dict:
    """Per-row inputs. x: game_id, is_home, team_spread, q10, q50, q90, proj_min (structural; theta role), r_<VOL>
    (per minute), p_<fg2_pct|fg3_pct|ft_pct>, optional inv_theta_<c> (per-player dispersion)."""
    q50 = np.clip(x["q50"].to_numpy(float), 0.0, 48.0)
    lo = np.maximum(q50 - x["q10"].to_numpy(float), 0.5) / Z90
    hi = np.maximum(x["q90"].to_numpy(float) - q50, 0.5) / Z90
    table = curve_table(params["curve"])
    role = role_index(q50)
    ef, vf = blowout_moments(x["team_spread"].to_numpy(float), role, table, params["sigma_margin"])
    # conformal factors target the total spread: shrink the noise so noise + blowout variance matches c x quantile sd
    sd_lo = np.sqrt(np.maximum((np.asarray(c_lo) * lo) ** 2 - vf, (0.5 * lo) ** 2))
    sd_hi = np.sqrt(np.maximum((np.asarray(c_hi) * hi) ** 2 - vf, (0.5 * hi) ** 2))
    tr = theta_index(x["proj_min"].to_numpy(float))
    inv_theta = {}
    for c in VOL:
        base = np.asarray(params["inv_theta"][c], float)[tr]
        col = f"inv_theta_{c}"
        inv_theta[c] = x[col].to_numpy(float) if col in x else base
    return {"game": x["game_id"].to_numpy(), "sign": np.where(x["is_home"].to_numpy() == 1, 1.0, -1.0),
            "spread": np.nan_to_num(x["team_spread"].to_numpy(float)), "q50": q50, "sd_lo": sd_lo, "sd_hi": sd_hi,
            "role": role, "ef": ef, "table": table, "rate": {c: np.nan_to_num(x[f"r_{c}"].to_numpy(float)) for c in VOL},
            "pct": {k: np.clip(np.nan_to_num(x[f"p_{v[1]}"].to_numpy(float), nan=0.0), 1e-4, 1 - 1e-4) for k, v in PCT.items()},
            "inv_theta": inv_theta}


def draws(inp: dict, params: dict, n: int, rng: np.random.Generator, rows: np.ndarray | None = None) -> dict[str, np.ndarray]:
    """Simulated stats (rows x n) for the rows given (all rows by default); game-shared draws per distinct game."""
    idx = np.arange(len(inp["q50"])) if rows is None else rows
    games, gi = np.unique(inp["game"][idx], return_inverse=True)
    G, R = len(games), len(idx)
    zm = rng.standard_normal((G, n), dtype=np.float32)
    zg = rng.standard_normal((G, n), dtype=np.float32) * params["sigma_game"]
    margin = -inp["spread"][idx, None] + inp["sign"][idx, None] * params["sigma_margin"] * zm[gi]
    mb = np.clip(np.digitize(np.abs(margin), MARGIN_BINS) - 1, 0, len(MARGIN_BINS) - 2)
    dev = inp["table"][inp["role"][idx, None], mb] - inp["ef"][idx, None]
    zr = rng.standard_normal((R, n), dtype=np.float32)
    noise = np.where(zr < 0, inp["sd_lo"][idx, None], inp["sd_hi"][idx, None]) * zr
    m = np.clip(inp["q50"][idx, None] + dev + noise, *MIN_CLIP).astype(np.float32)
    zp = rng.standard_normal((R, n), dtype=np.float32)
    sg2 = params["sigma_game"] ** 2
    cnt = {}
    for c in VOL:
        b = params["b"][c]
        lam = inp["rate"][c][idx, None] * m * np.exp(b * zp + zg[gi] - (b * b + sg2) / 2)
        it = inp["inv_theta"][c][idx]
        pos = it > 1e-6
        if pos.any():
            shape = np.where(pos, 1.0 / np.maximum(it, 1e-6), 1.0)[:, None]
            g = rng.gamma(np.broadcast_to(shape, lam.shape), 1.0).astype(np.float32) / shape
            lam = np.where(pos[:, None], lam * g, lam)
        cnt[c] = rng.poisson(lam).astype(np.int32)
    for k, (att, _) in PCT.items():
        p = inp["pct"][k][idx, None]
        kap = params["kappa"][k]
        if np.isfinite(kap):
            p = rng.beta(np.broadcast_to(kap * p, cnt[att].shape), np.broadcast_to(kap * (1 - p), cnt[att].shape))
        cnt[k] = rng.binomial(cnt[att], np.broadcast_to(p, cnt[att].shape)).astype(np.int32)
    out = {"min": np.rint(m).astype(np.int32), "pts": 2 * cnt["fg2m"] + 3 * cnt["fg3m"] + cnt["ftm"],
           "reb": cnt["oreb"] + cnt["dreb"], "ast": cnt["ast"], "fg3m": cnt["fg3m"], "stl": cnt["stl"],
           "blk": cnt["blk"], "tov": cnt["tov"]}
    out.update(pra=out["pts"] + out["reb"] + out["ast"], pr=out["pts"] + out["reb"], pa=out["pts"] + out["ast"],
               ra=out["reb"] + out["ast"])
    out["_min_cont"] = m
    return out


def cdf_grid(d: np.ndarray, g: int) -> np.ndarray:
    """rows x n integer draws -> rows x (g + 1) CDF P(X <= y), y = 0..g (the last cell is 1)."""
    R, n = d.shape
    v = np.clip(d, 0, g) + (g + 1) * np.arange(R)[:, None]
    h = np.bincount(v.ravel(), minlength=R * (g + 1)).reshape(R, g + 1)
    return np.cumsum(h, axis=1, dtype=np.float32) / n


def summarize(d: dict[str, np.ndarray], qs=(0.1, 0.25, 0.5, 0.75, 0.9)) -> pd.DataFrame:
    """Live summary per row: mean and quantiles of every stat (conditional on playing)."""
    cols = {}
    for s in STATS:
        x = d[s]
        cols[f"mean_{s}"] = x.mean(axis=1)
        for q, v in zip(qs, np.quantile(x, qs, axis=1)):
            cols[f"q{int(q * 100):02d}_{s}"] = v
    return pd.DataFrame(cols)


def player_dispersion(d: pd.DataFrame, params: dict, h: float = 40.0, k: float = 20.0) -> pd.DataFrame:
    """Point-in-time per-player inverse dispersion inv_theta_<c>: the ratio of his past excess variance
    ((y - mu)^2 - mu, mu = per-minute rate x actual minutes) to the group model's expectation, decayed over his
    played games (h games) and shrunk to 1 with k pseudo-games, clipped to [0.3, 3]; it scales the extra-Poisson
    variance. d: player_key, tip_utc, proj_min (structural; theta role), min, ok (played, counts for fitting),
    r_<c>, act_<c>. Returns columns on d's index (shared by the backtest and live runs)."""
    sg2 = params["sigma_game"] ** 2
    role = theta_index(d["proj_min"].to_numpy(float))
    m = d["min"].to_numpy(float)
    dec = 0.5 ** (1 / h)
    o = d.assign(_role=role).sort_values("tip_utc", kind="stable")
    ok = o["ok"].to_numpy(bool)
    out = {}
    for c in VOL:
        V = (1 + np.asarray(params["inv_theta"][c])[o["_role"].to_numpy()]) * np.exp(params["b"][c] ** 2 + sg2) - 1
        mu = np.nan_to_num(o[f"r_{c}"].to_numpy(float)) * np.nan_to_num(o["min"].to_numpy(float))
        y = o[f"act_{c}"].to_numpy(float)
        e = pd.DataFrame({"p": o["player_key"].to_numpy(), "ex": np.nan_to_num((y - mu) ** 2 - mu),
                          "ee": np.nan_to_num(mu ** 2 * V), "n": 1.0}, index=o.index)[ok]
        g = e.groupby("p", sort=False)
        r = (g["ex"].transform(lambda s: s.ewm(alpha=1 - dec, adjust=True).mean())
             / g["ee"].transform(lambda s: s.ewm(alpha=1 - dec, adjust=True).mean()).replace(0, np.nan)).fillna(1.0)
        w = (1 - dec ** g["n"].cumsum()) / (1 - dec)
        ratio = ((w * r + k) / (w + k)).clip(0.3, 3.0)
        # value after each played game -> the next game's pre-game value (forward-filled over non-played rows)
        full = pd.Series(np.nan, index=o.index)
        full[ratio.index] = ratio
        pre = full.groupby(o["player_key"].to_numpy(), sort=False).transform(lambda s: s.shift(1).ffill()).fillna(1.0)
        Vr = (1 + np.asarray(params["inv_theta"][c])[role]) * np.exp(params["b"][c] ** 2 + sg2) - 1
        out[f"inv_theta_{c}"] = np.maximum((1 + pre.reindex(d.index).to_numpy() * Vr) / np.exp(params["b"][c] ** 2 + sg2) - 1, 0.0)
    return pd.DataFrame(out, index=d.index)
