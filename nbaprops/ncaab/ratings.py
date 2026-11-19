"""NCAAM ratings: opponent-adjusted efficiency + tempo, point in time (M1 2026-11-19; M2 roster prior + team HCA).

Per game two efficiency rows (points per 100 possessions):
    home: 100 * home_pts / poss = mu + O[home] - D[away] + (h + H[home]) * not_neutral
    away: 100 * away_pts / poss = mu + O[away] - D[home] - (h + H[home]) * not_neutral
and one tempo row: possessions per 40 = mu_p + P[home] + P[away].
Weighted ridge least squares (Massey on efficiency): game weights decay with age (half-life `hl` days); each team
parameter is pulled toward its prior with strength `lam` (game-equivalents). Ratings for date D use dates < D only.

Prior for O / D (M1): last season's final rating x `carry`.
Prior for O / D (M2, `roster` given): (c0 + c1 x rp) x last season's rating + c2 x sum over incoming transfers of
  (their share of last-season minutes, relative to this team's) x their previous team's rating (nbaprops/ncaab/roster.py;
  rp / transfers seen in games before D; before a team's first game rp = last season's league mean, no transfers).
Team home court H: deviation from the league h, prior = carry_h x last season's H, strength lam_h.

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
    hl: float = np.inf        # recency half-life, days (inf = no decay)
    lam: float = 4.0          # prior strength (games) for team efficiency parameters
    lam_p: float = 2.0        # prior strength for tempo
    carry: float = 0.85       # M1 prior: last season's rating carried over
    carry_p: float = 0.6
    lam_h0: float = 20.0      # league home court prior strength
    team_hca: bool = False    # M2: team home-court deviations
    lam_h: float = 30.0
    carry_h: float = 0.8
    roster: bool = False      # M2: roster-continuity prior (needs `roster` frame)
    c0: float = 0.4
    c1: float = 0.9
    c2: float = 0.5


def _solve(A, b):
    return sl.cho_solve(sl.cho_factor(A), b)


def season_walk(g: pd.DataFrame, prev: dict | None, p: Params, roster: pd.DataFrame | None = None
                ) -> tuple[pd.DataFrame, dict]:
    """g: one season's D1 games. Returns per-game predictions (earlier dates only) and end-of-season ratings."""
    prev = prev or {}
    g = g.sort_values(["game_date", "game_id"]).reset_index(drop=True)
    teams = sorted(set(g.home_id) | set(g.away_id) | set(prev.get("O", {})))
    ix = {t: i for i, t in enumerate(teams)}
    n, m = len(teams), len(g)
    nH = n if p.team_hca else 0
    # columns: 0 mu, 1 h, 2.. O (n), D (n), H (nH)
    cO, cD, cH = 2, 2 + n, 2 + 2 * n
    K = 2 + 2 * n + nH
    hi = g.home_id.map(ix).to_numpy(); ai = g.away_id.map(ix).to_numpy()
    nh = (~g.neutral_site.fillna(False).astype(bool)).astype(float).to_numpy()
    r_, c_, v_ = [], [], []
    for k, (o, d, s) in enumerate(((hi, ai, 1.0), (ai, hi, -1.0))):
        base = k * m + np.arange(m)
        r_ += [base, base, base, base]; c_ += [np.zeros(m, int), np.ones(m, int), cO + o, cD + d]
        v_ += [np.ones(m), s * nh, np.ones(m), -np.ones(m)]
        if nH:
            r_.append(base); c_.append(cH + hi); v_.append(s * nh)
    XE = sp.csr_matrix((np.concatenate(v_), (np.concatenate(r_), np.concatenate(c_))), shape=(2 * m, K))
    rawposs = (g.h_poss + g.a_poss).to_numpy() / 2
    yE = np.r_[100 * g.home_score.to_numpy() / rawposs, 100 * g.away_score.to_numpy() / rawposs]
    XP = sp.csr_matrix((np.ones(3 * m), (np.tile(np.arange(m), 3), np.r_[np.zeros(m, int), 1 + hi, 1 + ai])), shape=(m, n + 1))
    yP = g.poss.to_numpy()
    ok = g.box_ok.to_numpy() & np.isfinite(yP) & (rawposs > 30)

    get = lambda key: np.array([prev.get(key, {}).get(t, 0.0) for t in teams])
    lastO, lastD, lastP, lastH = get("O"), get("D"), get("P"), get("H")
    mu0, h0, mup0 = prev.get("mu", 104.0), prev.get("h", 1.6), prev.get("mu_p", 68.5)
    rp_mean = prev.get("rp_mean", 0.5)
    rp_cur = np.full(n, rp_mean)
    tin_cur: dict[int, dict] = {}

    def prior_E():
        if p.roster:
            mult = p.c0 + p.c1 * rp_cur
            tO, tD = np.zeros(n), np.zeros(n)
            for i, tin in tin_cur.items():
                tO[i] = sum(s * prev.get("O", {}).get(t, 0.0) for t, s in tin.items())
                tD[i] = sum(s * prev.get("D", {}).get(t, 0.0) for t, s in tin.items())
            pO, pD = mult * lastO + p.c2 * tO, mult * lastD + p.c2 * tD
        else:
            pO, pD = p.carry * lastO, p.carry * lastD
        return np.r_[mu0, h0, pO, pD, p.carry_h * lastH if nH else []]

    lamE = np.r_[0.5, p.lam_h0, np.full(2 * n, p.lam), np.full(nH, p.lam_h)]
    priorE = prior_E()
    priorP = np.r_[mup0, p.carry_p * lastP]; lamP = np.r_[0.5, np.full(n, p.lam_p)]
    ros = {}
    if roster is not None and p.roster and len(roster):
        for r in roster.itertuples(index=False):
            ros.setdefault(r.game_id, []).append((r.team_id, r.rp, r.tin))

    dates = pd.to_datetime(g.game_date).to_numpy()
    ud = np.unique(dates)
    out = np.full((m, 6), np.nan)
    bE, bP = priorE.copy(), priorP.copy()
    t0 = ud.min()
    day = (dates - t0).astype("timedelta64[D]").astype(float)
    k = (np.log(2) / p.hl) if np.isfinite(p.hl) else 0.0
    AE = np.zeros((K, K)); cE = np.zeros(K); AP = np.zeros((n + 1, n + 1)); cP = np.zeros(n + 1)
    nseen = 0

    def H(i):
        return bE[cH + i] if nH else 0.0
    for d in ud:
        dd = float((d - t0).astype("timedelta64[D]").astype(float))
        s = np.exp(-k * dd)
        bE = _solve(s * AE + np.diag(lamE), s * cE + lamE * priorE)
        bP = _solve(s * AP + np.diag(lamP), s * cP + lamP * priorP)
        today = np.flatnonzero(dates == d)
        h_, a_ = hi[today], ai[today]
        hca = (bE[1] + (bE[cH + h_] if nH else 0.0)) * nh[today]
        eh = bE[0] + bE[cO + h_] - bE[cD + a_] + hca
        ea = bE[0] + bE[cO + a_] - bE[cD + h_] - hca
        po = bP[0] + bP[1 + h_] + bP[1 + a_]
        out[today] = np.c_[po * (eh - ea) / 100, po * (eh + ea) / 100, po, eh, ea, np.full(len(today), nseen)]
        fit = today[ok[today]]
        if len(fit):
            wt = np.exp(k * day[fit]); re = np.r_[fit, fit + m]; Xe = XE[re]; we = np.r_[wt, wt]
            AE += (Xe.T @ sp.diags(we) @ Xe).toarray(); cE += Xe.T @ (we * yE[re])
            Xp = XP[fit]; AP += (Xp.T @ sp.diags(wt) @ Xp).toarray(); cP += Xp.T @ (wt * yP[fit])
            nseen += len(fit)
        if ros:                                # roster info from today's games -> tomorrow's prior
            changed = False
            for gid in g.game_id.to_numpy()[today]:
                for t, rp, tin in ros.get(gid, []):
                    if t in ix:
                        if rp is not None and np.isfinite(rp):
                            rp_cur[ix[t]] = rp
                        tin_cur[ix[t]] = tin
                        changed = True
            if changed:
                priorE = prior_E()
    pred = pd.DataFrame(out, columns=["pred_margin", "pred_total", "pred_poss", "pred_eff_h", "pred_eff_a", "n_fit_games"])
    pred["game_id"] = g.game_id.to_numpy()
    # end of season: everything
    s = np.exp(-k * float((ud.max() - t0).astype("timedelta64[D]").astype(float)))
    bE = _solve(s * AE + np.diag(lamE), s * cE + lamE * priorE)
    bP = _solve(s * AP + np.diag(lamP), s * cP + lamP * priorP)
    end = {"O": dict(zip(teams, bE[cO:cO + n])), "D": dict(zip(teams, bE[cD:cD + n])), "P": dict(zip(teams, bP[1:])),
           "H": dict(zip(teams, bE[cH:cH + n])) if nH else {}, "mu": bE[0], "h": bE[1], "mu_p": bP[0],
           "rp_mean": float(np.mean(rp_cur)) if ros else prev.get("rp_mean", 0.5)}
    return pred, end


def walk(x: pd.DataFrame, p: Params, seasons: list[int] | None = None, roster: pd.DataFrame | None = None) -> pd.DataFrame:
    """All seasons in order (each season's prior = the previous season's end ratings). D1 v D1 games only."""
    x = x[x.d1].copy()
    prev, outs = None, []
    for s in sorted(x.season.unique()):
        gs = x[x.season == s]
        rs = roster[roster.season == s] if roster is not None else None
        pred, prev = season_walk(gs, prev, p, rs)
        if seasons is None or s in seasons:
            outs.append(pred)
    return x.merge(pd.concat(outs), on="game_id")
