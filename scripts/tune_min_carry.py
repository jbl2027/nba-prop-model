"""Tune the offseason minutes carryover (structural.MIN_CARRY_*) on 2022-23 opening games ONLY (tuning season).

    python -m scripts.tune_min_carry
Grid: half-life × (regular season only | all games) × scale. Objective: veterans' games 1-10 minutes MAE,
frozen at game 1. Writes data/processed/baseline/min_carry_grid_2022_23.csv.
"""
import itertools
import json

import pandas as pd

from nbaprops import structural as st
from scripts.backtest_cold_start import frozen, season_rows
from scripts.run_baseline import OUT, PARAMS, load


def main() -> None:
    params = json.loads(PARAMS.read_text())
    games, pg = load("games"), load("player_games")
    df = st.prepare(pg, games, pd.read_parquet(OUT / "players.parquet"))
    actual = st.add_combos(df[df["played"]].copy())[["game_id", "player_key", "season", "team"] + st.STATS]
    vets = set(actual.loc[actual["season"] == "2021-22", "player_key"])
    res = []
    for h, reg, sc in itertools.product([2, 10, 20, 41, 82, 1e6], [True, False], [1.0, 0.97, 0.95, 0.93]):
        st.MIN_CARRY_HALF_LIFE, st.MIN_CARRY_REGULAR_ONLY, st.MIN_CARRY_SCALE = h, reg, sc
        f = frozen(season_rows(st.project(df, params["padding_minutes"], params["rookie_minutes"]), actual, "2022-23"))
        d = f[f["player_key"].isin(vets) & (f["game_no"] <= 10)]
        res.append({"half_life": h, "regular_only": reg, "scale": sc, "n": len(d),
                    "min_mae": (d["proj_min"] - d["min"]).abs().mean(), "pts_mae": (d["proj_pts"] - d["pts"]).abs().mean()})
    t = pd.DataFrame(res).sort_values("min_mae")
    t.to_csv(OUT / "baseline" / "min_carry_grid_2022_23.csv", index=False)
    print(t.head(10).round(3).to_string(index=False))


if __name__ == "__main__":
    main()
