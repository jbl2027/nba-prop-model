"""Live Milestone 6 minutes (minutes | plays) for the daily pipeline: champion model from artifacts, features
built with the same nbaprops.minutes.assemble() as training (train/serve parity).

Inputs a slate run already has: the prepared frame (history + today's target rows), the structural projection,
the appearance share, today's roster with injury status (official report <= as-of, ESPN flags as fallback),
today's line snapshot and the schedule. Today's rest/B2B come from the schedule (no team_context row yet).
"""
from __future__ import annotations

import lightgbm as lgb
import numpy as np
import pandas as pd

from nbaprops import artifacts
from nbaprops import minutes as mn

NAME = "minutes"
FILES = ["q10.txt", "q50.txt", "q90.txt"]
COLS = ["game_id", "player_key", "nba_player_id", "team", "season", "season_type", "game_date", "tip_utc",
        "pos_group", "proj_min", "n_season", "n_hist", "games_since_return", "games_missed", "tc_games", "team_changer"]


class MinutesModel:
    def __init__(self, store=None, version: str | None = None):
        files, self.meta = artifacts.load(store or artifacts.SupabaseArtifacts(), NAME, FILES, version)
        self.models = {f[:3]: lgb.Booster(model_str=b.decode()) for f, b in files.items()}
        self.features = self.meta["features"]

    def predict(self, x: pd.DataFrame) -> pd.DataFrame:
        X = x[self.features]
        return pd.DataFrame({"m6_min": self.models["q50"].predict(X), "m6_q10": self.models["q10"].predict(X),
                             "m6_q90": self.models["q90"].predict(X)}, index=x.index)


def target_features(df: pd.DataFrame, proj: pd.DataFrame, share: pd.DataFrame, roster: pd.DataFrame,
                    all_games: pd.DataFrame, lines: pd.DataFrame, bios: pd.DataFrame, all_rows: bool = False) -> pd.DataFrame:
    """Feature rows for today's targets (df/proj/share from projector.project_slate, same index); all_rows: every
    row of df (history too; Milestone 7 redistribution needs the previous games)."""
    d = pd.concat([proj[COLS], mn.player_features(df), share], axis=1)
    d["min"], d["played"], d["listed"] = df["min"].values, df["played"].values, (~df["is_target"]).values
    keys = proj.loc[proj["is_target"], ["team", "espn_player_id", "game_id", "player_key"]]
    rep = roster[roster["injury_status"].notna()][["team", "espn_player_id", "injury_status"]].merge(
        keys, on=["team", "espn_player_id"])
    report = pd.DataFrame({"game_id": rep["game_id"], "team": rep["team"], "player_key": rep["player_key"],
                           "status": rep["injury_status"], "reason": roster.set_index(["team", "espn_player_id"])
                           .reindex(list(zip(rep["team"], rep["espn_player_id"])))
                           .get("injury_reason", pd.Series(index=rep.index, dtype=object)).values})
    games = all_games[all_games["season_type"].isin(("regular", "playin", "playoffs")) | all_games["game_id"].isin(keys["game_id"])]
    ctx = mn.schedule_rest(games[["game_id", "season", "game_date", "tip_utc", "home", "away"]])
    ln = lines[["game_id", "spread_home", "total"]] if len(lines) else pd.DataFrame(columns=["game_id", "spread_home", "total"])
    birth = bios.drop_duplicates("player_key").set_index("player_key")["birthdate"] if "birthdate" in bios else pd.Series(dtype=object)
    out = mn.assemble(d, report, ctx, ln, all_games, birth)
    out.index = d.index
    return out if all_rows else out[proj["is_target"].values]


def apply(proj: pd.DataFrame, pred: pd.DataFrame, scaled: list[str]) -> pd.DataFrame:
    """Replace structural minutes with the model's median and rescale counting projections (rates unchanged)."""
    p = proj.copy()
    p["proj_min_structural"] = p["proj_min"]
    p.loc[pred.index, ["m6_min", "m6_q10", "m6_q90"]] = pred.values
    ok = p["m6_min"].notna() & (p["proj_min"] > 0)
    ratio = np.where(ok, p["m6_min"].clip(lower=0) / p["proj_min"].where(p["proj_min"] > 0, 1.0), 1.0)
    for c in scaled:
        if f"proj_{c}" in p:
            p[f"proj_{c}"] = p[f"proj_{c}"] * ratio
    return p
