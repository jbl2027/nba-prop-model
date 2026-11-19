"""NCAAM M1: opponent-adjusted efficiency + tempo ratings, point in time (2026-11-19, docs/NCAAB_MODEL_PLAN.md).

Per game two efficiency rows (points per 100 possessions):
    home: 100 * home_pts / poss = mu + O[home] - D[away] + h   (h = 0 at neutral sites)
    away: 100 * away_pts / poss = mu + O[away] - D[home] - h
and one tempo row: possessions per 40 = mu_p + P[home] + P[away].
Weighted ridge least squares (Massey on efficiency): weights decay with game age (half-life `hl` days), every team
parameter is pulled toward its prior with strength `lam` (in game-equivalents): prior = last season's final rating x
`carry` (regressed to the mean). Ratings for date D use only games on dates < D (1-day embargo).

Prediction: poss = mu_p + P_h + P_a; margin = poss x (eff_h - eff_a) / 100; total = poss x (eff_h + eff_a) / 100.
"""
from __future__ import annotations

from dataclasses import dataclass

import numpy as np
import pandas as pd
import scipy.linalg as sl
import scipy.sparse as sp


@dataclass(frozen=True)
class Params:
    hl: float = 60.0          # recency half-life, days (inf = no decay)
    lam: float = 4.0          # prior strength (games) for team efficiency parameters
    lam_p: float = 4.0        # prior strength for tempo
    carry: float = 0.7        # last season's rating carried into the prior (rest regressed to 0 = average)
    carry_p: float = 0.8


def _fit(X, y, w, prior, lam_vec):
    W = sp.diags(w)
    A = (X.T @ W @ X).toarray() + np.diag(lam_vec)
    b = X.T @ (w * y) + lam_vec * prior
    return sl.cho_solve(sl.cho_factor(A), b)


def season_walk(g: pd.DataFrame, prev: dict | None, p: Params) -> tuple[pd.DataFrame, dict]:
    """g: one season's games (both teams' boxes present for fitting rows). Returns per-game predictions (fitted on
    earlier dates only) and the end-of-season ratings {'O','D','P' dicts, 'mu','h','mu_p'} for the next prior."""
    g = g.sort_values(["game_date", "game_id"]).reset_index(drop=True)
    teams = sorted(set(g.home_id) | set(g.away_id) | set((prev or {}).get("O", {})))
    ix = {t: i for i, t in enumerate(teams)}
    n = len(teams)
    # columns: 0 mu, 1 h, 2..n+1 O, n+2..2n+1 D
    m = len(g)
    hi = g.home_id.map(ix).to_numpy(); ai = g.away_id.map(ix).to_numpy()
    nh = (~g.neutral_site.fillna(False).astype(bool)).astype(float).to_numpy()
    def eff_X():
        r, c, v = [], [], []
        for k, (o, d, s) in enumerate(((hi, ai, 1.0), (ai, hi, -1.0))):
            base = k * m + np.arange(m)
            r += [base, base, base, base]; c += [np.zeros(m, int), np.ones(m, int), 2 + o, 2 + n + d]
            v += [np.ones(m), s * nh, np.ones(m), -np.ones(m)]
        return sp.csr_matrix((np.concatenate(v), (np.concatenate(r), np.concatenate(c))), shape=(2 * m, 2 * n + 2))
    XE = eff_X()
    rawposs = (g.h_poss + g.a_poss).to_numpy() / 2
    yE = np.r_[100 * g.home_score.to_numpy() / rawposs, 100 * g.away_score.to_numpy() / rawposs]
    XP = sp.csr_matrix((np.r_[np.ones(m), np.ones(m), np.ones(m)],
                        (np.tile(np.arange(m), 3), np.r_[np.zeros(m, int), 1 + hi, 1 + ai])), shape=(m, n + 1))
    yP = g.poss.to_numpy()
    ok = g.box_ok.to_numpy() & np.isfinite(yP) & (rawposs > 30)
    # priors
    prevO = np.array([(prev or {}).get("O", {}).get(t, 0.0) for t in teams]) * p.carry
    prevD = np.array([(prev or {}).get("D", {}).get(t, 0.0) for t in teams]) * p.carry
    prevP = np.array([(prev or {}).get("P", {}).get(t, 0.0) for t in teams]) * p.carry_p
    mu0, h0, mup0 = (prev or {}).get("mu", 104.0), (prev or {}).get("h", 1.6), (prev or {}).get("mu_p", 68.5)
    priorE = np.r_[mu0, h0, prevO, prevD]; lamE = np.r_[0.5, 20.0, np.full(2 * n, p.lam)]
    priorP = np.r_[mup0, prevP]; lamP = np.r_[0.5, np.full(n, p.lam_p)]
    dates = pd.to_datetime(g.game_date).to_numpy()
    ud = np.unique(dates)
    out = np.full((m, 6), np.nan)          # margin, total, poss, eff_h, eff_a, n_prior_games
    bE, bP = priorE.copy(), priorP.copy()
    # running normal equations: weight of a game on date t seen from date d = 0.5^((d - t)/hl)
    #   = 0.5^(d/hl) * 2^(t/hl): accumulate 2^(t/hl)-scaled sums, rescale at each date (t in days from season start)
    t0 = ud.min()
    day = ((dates - t0).astype("timedelta64[D]").astype(float))
    k = (np.log(2) / p.hl) if np.isfinite(p.hl) else 0.0
    AE = np.zeros((2 * n + 2, 2 * n + 2)); cE = np.zeros(2 * n + 2)
    AP = np.zeros((n + 1, n + 1)); cP = np.zeros(n + 1)
    nseen = 0
    for d in ud:
        dd = float((d - t0).astype("timedelta64[D]").astype(float))
        if nseen:
            s = np.exp(-k * dd)
            bE = sl.cho_solve(sl.cho_factor(s * AE + np.diag(lamE)), s * cE + lamE * priorE)
            bP = sl.cho_solve(sl.cho_factor(s * AP + np.diag(lamP)), s * cP + lamP * priorP)
        today = np.flatnonzero(dates == d)
        h_, a_ = hi[today], ai[today]
        eh = bE[0] + bE[2 + h_] - bE[2 + n + a_] + bE[1] * nh[today]
        ea = bE[0] + bE[2 + a_] - bE[2 + n + h_] - bE[1] * nh[today]
        po = bP[0] + bP[1 + h_] + bP[1 + a_]
        out[today, 0] = po * (eh - ea) / 100; out[today, 1] = po * (eh + ea) / 100
        out[today, 2] = po; out[today, 3] = eh; out[today, 4] = ea
        out[today, 5] = nseen
        fit = today[ok[today]]                  # today's finals enter the sums for later dates
        if len(fit):
            wt = np.exp(k * day[fit])
            re = np.r_[fit, fit + m]
            Xe = XE[re]; we = np.r_[wt, wt]
            AE += (Xe.T @ sp.diags(we) @ Xe).toarray(); cE += Xe.T @ (we * yE[re])
            Xp = XP[fit]
            AP += (Xp.T @ sp.diags(wt) @ Xp).toarray(); cP += Xp.T @ (wt * yP[fit])
            nseen += len(fit)
    pred = pd.DataFrame(out, columns=["pred_margin", "pred_total", "pred_poss", "pred_eff_h", "pred_eff_a", "n_fit_games"])
    pred["game_id"] = g.game_id.to_numpy()
    # end-of-season ratings (all games)
    pr = np.flatnonzero(ok)
    last = dates.max()
    age = (last - dates[pr]).astype("timedelta64[D]").astype(float)
    w = np.power(0.5, age / p.hl) if np.isfinite(p.hl) else np.ones(len(pr))
    bE = _fit(XE[np.r_[pr, pr + m]], yE[np.r_[pr, pr + m]], np.r_[w, w], priorE, lamE)
    bP = _fit(XP[pr], yP[pr], w, priorP, lamP)
    end = {"O": dict(zip(teams, bE[2:2 + n])), "D": dict(zip(teams, bE[2 + n:])), "P": dict(zip(teams, bP[1:])),
           "mu": bE[0], "h": bE[1], "mu_p": bP[0]}
    return pred, end


def walk(x: pd.DataFrame, p: Params, seasons: list[int] | None = None) -> pd.DataFrame:
    """All seasons in order (each season's prior = the previous season's end ratings). D1 v D1 games only."""
    x = x[x.d1].copy()
    prev, outs = None, []
    for s in sorted(x.season.unique()):
        g = x[x.season == s]
        pred, prev = season_walk(g, prev, p)
        if seasons is None or s in seasons:
            outs.append(pred)
    return x.merge(pd.concat(outs), on="game_id")
