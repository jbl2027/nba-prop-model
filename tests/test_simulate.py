"""Milestone 8 simulator: means follow rate x minutes, combos are summed within a draw, game draws are shared."""
import numpy as np
import pandas as pd

from nbaprops import simulate as sim

PARAMS = {"sigma_margin": 14.0, "sigma_game": 0.05, "curve": [], "b": {c: 0.1 for c in sim.VOL},
          "inv_theta": {c: [0.05] * 4 for c in sim.VOL}, "kappa": {"fg2m": 500.0, "fg3m": float("inf"), "ftm": 80.0}}


def rows(n_players=2):
    x = pd.DataFrame({"game_id": ["g"] * n_players, "is_home": [1, 0][:n_players], "team_spread": [-5.0, 5.0][:n_players],
                      "q10": 24.0, "q50": 30.0, "q90": 35.0, "proj_min": 30.0, "p_fg2_pct": 0.5, "p_fg3_pct": 0.36,
                      "p_ft_pct": 0.8})
    for c in sim.VOL:
        x[f"r_{c}"] = 0.2
    return x


def test_means_and_combos():
    inp = sim.prepare(rows(), PARAMS)
    d = sim.draws(inp, PARAMS, 20000, np.random.default_rng(0))
    m = d["_min_cont"].mean()
    assert abs(d["ast"].mean() / (0.2 * m) - 1) < 0.02
    assert abs(d["pts"].mean() / (0.2 * m * (2 * 0.5 + 3 * 0.36 + 0.8)) - 1) < 0.02
    assert (d["pra"] == d["pts"] + d["reb"] + d["ast"]).all() and (d["ra"] == d["reb"] + d["ast"]).all()
    assert d["min"].min() >= 1 and d["min"].max() <= 53


def test_conformal_scale_widens_minutes():
    narrow = sim.draws(sim.prepare(rows(), PARAMS), PARAMS, 20000, np.random.default_rng(1))["_min_cont"]
    wide = sim.draws(sim.prepare(rows(), PARAMS, 1.5, 1.5), PARAMS, 20000, np.random.default_rng(1))["_min_cont"]
    assert wide.std() > 1.3 * narrow.std()


def test_cdf_grid():
    F = sim.cdf_grid(np.array([[0, 1, 1, 5, 99]]), 10)
    assert F.shape == (1, 11) and np.isclose(F[0, 0], 0.2) and np.isclose(F[0, 1], 0.6) and F[0, -1] == 1
