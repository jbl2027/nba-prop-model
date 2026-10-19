"""Live Milestone 7 component rates, SHADOW MODE only: projected alongside the champion on the same player-games,
stored as separate rows and graded, never shown on the dashboard (views read run_kind = 'live' only).

Shadow rows: run_id = champion run_id + SUFFIX, run_kind = 'shadow' (live) / '<kind>_shadow' (replay, test),
model_version = champion version + '+m7-rates-<artifact version>'. Same minutes, P(play), status and lines as
the champion row; only the per-minute component rates differ:
  rate_c = (1 - lambda_c) x tuned structural rate_c + lambda_c x LightGBM rate_c   (reference/rates_model.json)
  proj_c = rate_c x the champion's final minutes;  PTS = 2 FG2M + 3 FG3M + FTM, combos summed.
Features are built like scripts/rates_model.build (train/serve parity): tuned structural estimates, the shared
Milestone 6 features (minutes.assemble), redistribution and team pace/opponent features (nbaprops/rates.py) and
travel / time zone / altitude from tables.team_context with today's venue (inputs.slate).
"""
from __future__ import annotations

import lightgbm as lgb
import numpy as np
import pandas as pd

from nbaprops import artifacts, tables
from nbaprops import rates as rt
from nbaprops import structural as st

NAME = "rates"
SUFFIX = "~m7"
COMP = ["fg2a", "fg2m", "fg3a", "fg3m", "fta", "ftm", "oreb", "dreb", "ast", "stl", "blk", "tov"]
TG_COLS = "game_id,team,opp,is_home,fg2m,fg2a,fg3m,fg3a,ftm,fta,oreb,dreb,ast,stl,blk,tov,pf,pts,opp_pts,poss,game_poss,pace"
CTX_GAME_COLS = "game_id,season,season_type,game_date,tip_utc,home,away,venue_id,neutral_site,home_score"


class RatesModel:
    def __init__(self, store=None, version: str | None = None):
        s = store or artifacts.SupabaseArtifacts()
        v = version or artifacts.pointer(s, NAME)["champion"]
        _, self.meta = artifacts.load(s, NAME, [], v)
        self.choice = self.meta["choice"]
        files, _ = artifacts.load(s, NAME, [f"{c}.txt" for c, ch in self.choice.items() if ch["lambda"] > 0], v)
        self.models = {f[:-4]: lgb.Booster(model_str=b.decode()) for f, b in files.items()}
        self.features = self.meta["features"]

    def rates(self, x: pd.DataFrame) -> pd.DataFrame:
        out = pd.DataFrame(index=x.index)
        X = x[self.features]
        for c in COMP:
            lam = self.choice[c]["lambda"]
            base = x[f"r_{c}"].fillna(0).to_numpy()
            out[f"m7_r_{c}"] = base if lam == 0 else (1 - lam) * base + lam * np.clip(self.models[c].predict(X), 0, None)
        return out


def load_context(store, season: str) -> dict:
    """History the M7 features need beyond the structural inputs: team box totals (pace / opponent features) and
    this season's final games with venues (travel / time zone / altitude)."""
    tg = store.read("team_games", TG_COLS)
    g = store.read("games", CTX_GAME_COLS, {"season": f"eq.{season}"})
    g = g[g["home_score"].notna() & g["season_type"].isin(st.HISTORY_TYPES)].drop(columns="home_score")
    g["tip_utc"] = pd.to_datetime(g["tip_utc"], utc=True)
    return {"team_games": tg, "season_games": g}


def features(df: pd.DataFrame, x_all: pd.DataFrame, params: dict, k_scale: dict, h_scale: dict, all_games: pd.DataFrame,
             games: list[dict], ctx: dict) -> pd.DataFrame:
    """Feature rows for today's targets. df: structural.prepare frame (history + targets); x_all: minutes.assemble
    output for every row of df (same index)."""
    tuned = st.project(df, params["padding_minutes"], params["rookie_minutes"], k_scale=k_scale, h_scale=h_scale)
    d = x_all.copy()
    pm = tuned["proj_min"].where(tuned["proj_min"] > 0)
    for c in COMP:
        d[f"r_{c}"] = (tuned[f"proj_{c}"] / pm).values
    for c in ("fg2_pct", "fg3_pct", "ft_pct"):
        d[f"proj_{c}"] = tuned[f"proj_{c}"].values
    d["r_usg"] = d["r_fg2a"] + d["r_fg3a"] + 0.44 * d["r_fta"] + d["r_tov"]
    d["r_reb"] = d["r_oreb"] + d["r_dreb"]
    target = df["is_target"].to_numpy()
    today = set(d.loc[target, "game_id"])
    # redistribution: today's games + each team's previous game (the candidate pool)
    hist = d[~target].sort_values("tip_utc")
    prev = set(hist.groupby("team")["game_id"].last())
    red = rt.redistribution(d[d["game_id"].isin(today | prev)])
    # team pace / opponent: history + today's team-games (no box yet), league = all earlier dates
    gf = all_games[["game_id", "tip_utc", "game_date", "season_type"]].copy()
    gf["game_date"] = pd.to_datetime(gf["game_date"]).dt.date.astype(str)
    hist_ids = set(gf.loc[gf["season_type"].isin(st.HISTORY_TYPES), "game_id"])
    tg = ctx["team_games"]
    tg = tg[tg["game_id"].isin(hist_ids - today)]       # a replay's store already holds today's box: never use it
    new = pd.DataFrame([{"game_id": g["espn_game_id"], "team": t, "opp": o}
                        for g in games for t, o in ((g["home"], g["away"]), (g["away"], g["home"]))])
    tg = pd.concat([tg, new], ignore_index=True)
    for c in TG_COLS.split(",")[4:]:
        tg[c] = pd.to_numeric(tg[c], errors="coerce")
    tf = rt.team_features(tg, gf)
    tf = tf[tf["game_id"].isin(today)]
    # schedule context with today's venue
    sg = ctx["season_games"]
    gt = pd.DataFrame([{"game_id": g["espn_game_id"], "season": g["season"], "season_type": g["season_type"],
                        "game_date": g["game_date"], "tip_utc": pd.Timestamp(g["tip_utc"]).tz_convert("UTC"),
                        "home": g["home"], "away": g["away"], "venue_id": g.get("venue_id"),
                        "neutral_site": g.get("neutral_site")} for g in games])
    sched = pd.concat([sg[sg["season"].isin(gt["season"])], gt], ignore_index=True).drop_duplicates("game_id", keep="last")
    tc = tables.team_context(sched)
    tc = tc[tc["game_id"].isin(today)][["game_id", "team", "travel_km", "tz_shift_h", "high_altitude_visit", "rest_diff"]]
    out = d[target].reset_index().merge(red, on=["game_id", "team", "player_key"], how="left") \
        .merge(tf, on=["game_id", "team"], how="left").merge(tc, on=["game_id", "team"], how="left").set_index("index")
    out["high_altitude_visit"] = out["high_altitude_visit"].astype(float)
    for c in ("travel_km", "tz_shift_h", "rest_diff"):
        out[c] = pd.to_numeric(out[c], errors="coerce")
    return out


def shadow_rows(out: pd.DataFrame, m7: pd.DataFrame, version: str) -> pd.DataFrame:
    """Champion projection rows (projector.finalize) -> shadow rows with M7 rates x the champion's minutes."""
    s = out.drop(columns=[c for c in out if c.startswith("proj_") and c != "proj_min"]).merge(
        m7, on=["game_id", "player_key"], how="left")
    m = s["proj_min"].fillna(0)
    for c in COMP:
        s[f"proj_{c}"] = s[f"m7_r_{c}"] * m
    s["proj_pts"] = 2 * s["proj_fg2m"] + 3 * s["proj_fg3m"] + s["proj_ftm"]
    s["proj_reb"] = s["proj_oreb"] + s["proj_dreb"]
    s = st.add_combos(s, prefix="proj_")
    kind = out["run_kind"].iloc[0]
    s["run_id"] = s["run_id"] + SUFFIX
    s["run_kind"] = "shadow" if kind == "live" else f"{kind}_shadow"
    s["model_version"] = s["model_version"] + f"+m7-rates-{version}"
    return s[list(out.columns)]
