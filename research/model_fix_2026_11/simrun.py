"""Re-run the live simulator from stored projection rows with variants; store CDF grids per player-game."""
from core import *
from nbaprops import simulate as sim
from nbaprops.pipeline import sim_live
CFG = json.loads((ROOT / "reference/sim_params.json").read_text())

def inputs(P, D):
    x = P.merge(D[["run_id", "game_id", "player_key", "m6_x10"]], on=["run_id", "game_id", "player_key"])
    m6 = np.stack(x.m6_x10.to_numpy()) / 10.0
    out = pd.DataFrame({"game_id": x.game_id.to_numpy(), "player_key": x.player_key.to_numpy(), "is_home": x.is_home.astype(int).to_numpy(),
                        "q50": x.proj_min.to_numpy(float), "q10": m6[:, 0], "q90": m6[:, 2], "proj_min": x.proj_min.to_numpy(float),
                        "run_id": x.run_id.to_numpy(), "game_date": x.game_date.to_numpy()})
    out["team_spread"] = np.where(out.is_home == 1, x.spread_home, -x.spread_home)
    m = x.proj_min.where(x.proj_min > 0).to_numpy(float)
    for c in sim.VOL: out[f"r_{c}"] = x[f"proj_{c}"].to_numpy(float) / m
    for mk, (att, pc) in sim.PCT.items():
        a = x[f"proj_{att}"].to_numpy(float); out[f"p_{pc}"] = np.where(a > 0, x[f"proj_{mk}"].to_numpy(float) / np.where(a > 0, a, 1), 0.0)
    return out[(out.q50 > 0) & np.isfinite(out.q10) & np.isfinite(out.q90)].reset_index(drop=True)

def run(x, n=4000, seed=0, params=None, c_lo=None, c_hi=None, rate_sd=0.0, min_shift=None, maps=None, stats=("min", *MK)):
    """Returns dict stat -> CDF array rows x (G+1) (no recal unless maps given: stat -> R at knots)."""
    params = params or CFG["params"]
    c = CFG["minutes_conformal_last"]
    xx = x.copy()
    if min_shift is not None: xx["q50"] = np.clip(xx.q50 + min_shift(xx), 1, 48); xx["q10"] += min_shift(xx); xx["q90"] += min_shift(xx)
    inp = sim.prepare(xx, params, c["c_lo"] if c_lo is None else c_lo, c["c_hi"] if c_hi is None else c_hi)
    rng = np.random.default_rng(seed)
    F = {s: np.zeros((len(xx), sim.GRID[s] + 1), np.float32) for s in stats}
    for g in pd.unique(inp["game"]):
        rows = np.flatnonzero(inp["game"] == g)
        if rate_sd > 0:   # talent / rate uncertainty: one lognormal multiplier per player-draw on every volume rate
            saved = {cc: inp["rate"][cc].copy() for cc in sim.VOL}
        d = sim.draws(inp, params, n, rng, rows) if rate_sd == 0 else draws_rsd(inp, params, n, rng, rows, rate_sd)
        for s in stats:
            Fi = sim.cdf_grid(d[s], sim.GRID[s]).astype(np.float64)
            if maps and s in maps: Fi = np.interp(Fi, CFG["recal_last"]["knots"], maps[s]); Fi[:, -1] = 1
            F[s][rows] = Fi
    return F

def draws_rsd(inp, params, n, rng, rows, sd):
    """Same as sim.draws but each player-draw's rates get exp(sd z - sd^2/2) (shared across components)."""
    z = rng.standard_normal((len(rows), n)).astype(np.float32)
    mult = np.exp(sd * z - sd * sd / 2)
    # implement by scaling minutes-independent rate: wrap via a temporary b loading on a shared factor
    # simplest: draw normally then thin/boost counts is wrong; instead copy sim.draws with rate multiplier
    import types
    idx = rows
    games, gi = np.unique(inp["game"][idx], return_inverse=True)
    G, R = len(games), len(idx)
    zm = rng.standard_normal((G, n), dtype=np.float32)
    zg = rng.standard_normal((G, n), dtype=np.float32) * params["sigma_game"]
    margin = -inp["spread"][idx, None] + inp["sign"][idx, None] * params["sigma_margin"] * zm[gi]
    mb = np.clip(np.digitize(np.abs(margin), sim.MARGIN_BINS) - 1, 0, len(sim.MARGIN_BINS) - 2)
    dev = inp["table"][inp["role"][idx, None], mb] - inp["ef"][idx, None]
    zr = rng.standard_normal((R, n), dtype=np.float32)
    noise = np.where(zr < 0, inp["sd_lo"][idx, None], inp["sd_hi"][idx, None]) * zr
    m = np.clip(inp["q50"][idx, None] + dev + noise, *sim.MIN_CLIP).astype(np.float32)
    zp = rng.standard_normal((R, n), dtype=np.float32)
    sg2 = params["sigma_game"] ** 2
    cnt = {}
    for c in sim.VOL:
        b = params["b"][c]
        lam = inp["rate"][c][idx, None] * m * mult * np.exp(b * zp + zg[gi] - (b * b + sg2) / 2)
        it = inp["inv_theta"][c][idx]; pos = it > 1e-6
        if pos.any():
            shape = np.where(pos, 1.0 / np.maximum(it, 1e-6), 1.0)[:, None]
            g = rng.gamma(np.broadcast_to(shape, lam.shape), 1.0).astype(np.float32) / shape
            lam = np.where(pos[:, None], lam * g, lam)
        cnt[c] = rng.poisson(lam).astype(np.int32)
    for k, (att, _) in sim.PCT.items():
        p = inp["pct"][k][idx, None]; kap = params["kappa"][k]
        if np.isfinite(kap): p = rng.beta(np.broadcast_to(kap * p, cnt[att].shape), np.broadcast_to(kap * (1 - p), cnt[att].shape))
        cnt[k] = rng.binomial(cnt[att], np.broadcast_to(p, cnt[att].shape)).astype(np.int32)
    out = {"min": np.rint(m).astype(np.int32), "pts": 2 * cnt["fg2m"] + 3 * cnt["fg3m"] + cnt["ftm"], "reb": cnt["oreb"] + cnt["dreb"], "ast": cnt["ast"], "fg3m": cnt["fg3m"]}
    out.update(pra=out["pts"] + out["reb"] + out["ast"], pr=out["pts"] + out["reb"], pa=out["pts"] + out["ast"], ra=out["reb"] + out["ast"])
    return out

def p_over(F, x, O):
    """O offers (game_id, player_key, market, line) -> P(over), P(push) from CDF grids F aligned with x rows."""
    pos = pd.Series(np.arange(len(x)), index=pd.MultiIndex.from_arrays([x.game_id, x.player_key]))
    key = pd.MultiIndex.from_arrays([O.game_id, O.player_key])
    i = pos.reindex(key).to_numpy()
    po, pp = np.full(len(O), np.nan), np.zeros(len(O))
    ok = ~np.isnan(i)
    for m in MK:
        sel = ok & (O.market.to_numpy() == m)
        if not sel.any(): continue
        Fm = F[m]; r = i[sel].astype(int); ln = O.line.to_numpy()[sel]; G = Fm.shape[1] - 1
        k = np.floor(ln).astype(int)                       # over = X >= k+1 -> 1 - F(k)
        Fk = Fm[r, np.clip(k, 0, G)]
        po[sel] = 1 - Fk
        isint = ln == np.floor(ln)
        Fk1 = np.where(k - 1 >= 0, Fm[r, np.clip(k - 1, 0, G)], 0.0)
        pp[sel] = np.where(isint, Fk - Fk1, 0.0)
    return po, pp
