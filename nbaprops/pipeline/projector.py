"""Live projections: the same structural code as the backtests (train/serve parity), applied to today's
roster rows appended to the stored history. Only games that tipped before the as-of time are history.
"""
from __future__ import annotations

import datetime as dt
import json
import os
from pathlib import Path

import numpy as np
import pandas as pd

from nbaprops import availability as av
from nbaprops import flags
from nbaprops import structural as st

PARAMS = Path(__file__).resolve().parents[2] / "reference" / "structural_params.json"
PG_COLS = ("game_id,espn_player_id,nba_player_id,player_name,team,starter,did_not_play,min,fg2m,fg2a,fg3m,fg3a,"
           "ftm,fta,oreb,dreb,ast,stl,blk,tov,pf,pts,dq_flag")
GAME_COLS = "game_id,season,season_type,game_date,tip_utc,home,away,home_score,away_score,n_ot"
BIO_COLS = "nba_player_id,espn_player_id,player_name,position,draft_year,draft_round,draft_number,birthdate"
TUNED = Path(__file__).resolve().parents[2] / "reference" / "structural_tuned.json"
# Milestone 6 minutes model: "structural" (default) or "lgbm" (champion from Storage; see minutes_live.py)
MINUTES_MODEL = flags.MINUTES_MODEL
# Milestone 7 component rates in SHADOW MODE: "on" stores and grades them next to the champion (rates_live.py)
RATES_SHADOW = flags.RATES_SHADOW
# Teams over 240 expected minutes: keep players projected 28+ fixed, scale the rest down (tested in
# reports/m3_stopgaps.md: better on every prop stat, minutes MAE +0.03 in-season). On: user approved 2026-10-18.
BENCH_SCALE_DOWN = True
PROJ_OUT = ["min", "pts", "reb", "ast", "fg3m", "stl", "blk", "tov", "pra", "pr", "pa", "ra",
            "fg2a", "fg3a", "fta", "fg2m", "ftm", "oreb", "dreb"]


def model_version() -> str:
    sha = os.environ.get("GITHUB_SHA", "")[:7]
    return "structural-v1" + flags.version_tags() + (f"@{sha}" if sha else "")


def load_params() -> dict:
    return json.loads(PARAMS.read_text())


def load_history(store, asof_utc: dt.datetime) -> tuple[pd.DataFrame, pd.DataFrame]:
    """(games, player_games) for completed games that tipped before asof (scheduled slate rows excluded)."""
    games = store.read("games", GAME_COLS)
    games["tip_utc"] = pd.to_datetime(games["tip_utc"], utc=True)
    games = games[(games["tip_utc"] < pd.Timestamp(asof_utc)) & games["home_score"].notna()]  # final games only
    pg = read_player_games(store, games)
    pg = pg[pg["game_id"].isin(games["game_id"])]
    pg["nba_player_id"] = pd.to_numeric(pg["nba_player_id"], errors="coerce").astype("Int64")
    return games, pg


# player_games is ~174k rows (~50 MB of REST egress per full read, 3 runs a day). With NBAPROPS_HISTORY_CACHE (a
# directory daily.yml keeps between runs with actions/cache) only games of the last RECENT_DAYS are re-read; older rows
# come from the cache, which is used only if it matches the server's row count and dq_flag count (a DQ fix or any other
# change outside the window -> one full read).
HISTORY_CACHE = os.environ.get("NBAPROPS_HISTORY_CACHE", "")
RECENT_DAYS = 14


def read_player_games(store, games: pd.DataFrame) -> pd.DataFrame:
    if not HISTORY_CACHE or getattr(store, "name", "") != "supabase" or not len(games):
        return store.read("player_games", PG_COLS)
    from nbaprops import db
    path = Path(HISTORY_CACHE) / "player_games.parquet"
    d = pd.to_datetime(games["game_date"])
    recent = sorted(games.loc[d >= d.max() - pd.Timedelta(days=RECENT_DAYS), "game_id"].astype(str))
    pg = None
    if path.exists():
        old = pd.read_parquet(path)
        old = old[~old["game_id"].astype(str).isin(recent)]
        new = store.read("player_games", PG_COLS, {"game_id": f"in.({','.join(recent)})"}) if recent else pd.DataFrame()
        pg = pd.concat([old, new], ignore_index=True) if len(new) else old
        if len(pg) != db.count("player_games") or int(pg["dq_flag"].astype(bool).sum()) != db.count(
                "player_games", _raw={"dq_flag": "is.true"}):
            pg = None
        elif set(new.columns) - set(old.columns):
            pg = None       # a cache written before a column was added (starter, for M6): one full read
    if pg is None:
        pg = store.read("player_games", PG_COLS)
    pg = pg.sort_values(["game_id", "espn_player_id"], key=lambda s: s.astype(str), ignore_index=True)
    path.parent.mkdir(parents=True, exist_ok=True)
    pg.to_parquet(path.with_suffix(".tmp"), index=False)
    path.with_suffix(".tmp").replace(path)
    return pg


def load_bios(store, e2n: dict[str, int]) -> pd.DataFrame:
    """players (keyed by nba id) + ESPN-only bios (players not in the crosswalk get 'e:<espn id>')."""
    players = store.read("players", BIO_COLS)
    eb = store.read("espn_bios", "espn_player_id,player_name,position,draft_year,draft_round,draft_number,birthdate")
    frames = []
    if len(players):
        p = players.copy()
        p["player_key"] = st.player_key(pd.to_numeric(p["nba_player_id"]), p["espn_player_id"])
        frames.append(p)
    if len(eb):
        e = eb.copy()
        nba = e["espn_player_id"].map(e2n)
        e["player_key"] = st.player_key(nba, e["espn_player_id"])
        frames.append(e)
    b = pd.concat(frames, ignore_index=True).drop_duplicates("player_key")
    for c in ("draft_year", "draft_round", "draft_number"):
        b[c] = pd.to_numeric(b[c], errors="coerce")
    return b


def target_rows(games: list[dict], roster: pd.DataFrame, e2n: dict[str, int]) -> pd.DataFrame:
    """One player_games-shaped row per roster player per target game (stats empty, is_target=True)."""
    rows = []
    for g in games:
        for r in roster[roster["team"].isin([g["home"], g["away"]])].itertuples(index=False):
            rows.append({"game_id": g["espn_game_id"], "espn_player_id": r.espn_player_id,
                         "nba_player_id": e2n.get(r.espn_player_id), "player_name": r.player_name,
                         "team": r.team, "did_not_play": False, "dq_flag": False, "is_target": True})
    t = pd.DataFrame(rows)
    t["nba_player_id"] = pd.to_numeric(t["nba_player_id"]).astype("Int64")
    return t


def game_frame(games: list[dict]) -> pd.DataFrame:
    return pd.DataFrame([{"game_id": g["espn_game_id"], "season": g["season"], "season_type": g["season_type"],
                          "game_date": g["game_date"], "tip_utc": pd.Timestamp(g["tip_utc"]).tz_convert("UTC"),
                          "home": g["home"], "away": g["away"]} for g in games])


def mpg10(df: pd.DataFrame) -> pd.Series:
    """Mean minutes over each row's previous 10 played games (any season; NaN without one), as scripts/pplay_model.py."""
    played = df["played"].astype(bool).to_numpy()
    pk = df["player_key"].to_numpy()
    after = pd.Series(np.nan, index=df.index)          # mean of the last 10 played games, including this one
    after[played] = (df.loc[played, "min"].astype(float).groupby(pk[played], sort=False)
                     .transform(lambda s: s.rolling(10, min_periods=1).mean()))
    return after.groupby(pk, sort=False).transform(lambda s: s.shift(1).ffill())


def project_slate(hist_games: pd.DataFrame, hist_pg: pd.DataFrame, bios: pd.DataFrame, games: list[dict],
                  roster: pd.DataFrame, e2n: dict[str, int], params: dict, lines: pd.DataFrame | None = None,
                  minutes_model=None, rates_model=None, rates_ctx: dict | None = None) -> pd.DataFrame:
    """Structural projections for today's roster rows; with minutes_model (minutes_live.MinutesModel) the
    minutes come from the Milestone 6 model and counting stats are rescaled to them (rates unchanged).
    With rates_model (rates_live.RatesModel, shadow mode) the target rows also get the M7 rates m7_r_<component>."""
    tg = target_rows(games, roster, e2n)
    all_games = pd.concat([hist_games, game_frame(games)], ignore_index=True).drop_duplicates("game_id", keep="last")
    pg = pd.concat([hist_pg.assign(is_target=False), tg], ignore_index=True)
    df = st.prepare(pg, all_games, bios)
    kh = json.loads(TUNED.read_text()) if flags.TUNED_KH else {}    # Milestone 4 tuned padding / half-lives
    proj = st.project(df, params["padding_minutes"], params["rookie_minutes"], k_scale=kh.get("k_scale"),
                      h_scale=kh.get("h_scale"))
    share = av.appearance_share(df, all_games, params["appearance_prior"], rows=df["is_target"].to_numpy())
    if flags.PPLAY == "m5":        # prior-10-played-game minutes (M5 P(play) feature mpg >= 20)
        proj["mpg10"] = mpg10(df).to_numpy()
    proj = proj.join(share)
    if minutes_model is not None or rates_model is not None:
        from nbaprops.pipeline import minutes_live
        x_all = minutes_live.target_features(df, proj, share, roster, all_games,
                                             lines if lines is not None else pd.DataFrame(), bios, all_rows=True)
        x = x_all[proj["is_target"].values]
    if rates_model is not None:
        from nbaprops.pipeline import rates_live
        rx = rates_live.features(df, x_all, params, rates_model.meta["k_scale"], rates_model.meta["h_scale"],
                                 all_games, games, rates_ctx)
        if os.environ.get("NBAPROPS_DUMP_FEATURES"):          # parity checks (scripts/rates_parity.py)
            rx.to_parquet(os.environ["NBAPROPS_DUMP_FEATURES"])
        proj = proj.join(rates_model.rates(rx))
    if minutes_model is not None:
        proj = minutes_live.apply(proj, minutes_model.predict(x), av.SCALED)
    if flags.SIM:       # Milestone 8 per-player dispersion from his history
        from nbaprops.pipeline import sim_live
        proj = proj.join(sim_live.dispersion(df, proj))
    return proj[proj["is_target"]].copy()


def finalize(proj: pd.DataFrame, roster: pd.DataFrame, games: list[dict], lines: pd.DataFrame, run: dict) -> pd.DataFrame:
    """Projection table rows: model output + injury status / P(play) + line snapshot + run metadata.
    P(play): injury status table when listed (official report or ESPN flag), else the appearance share."""
    gi = {g["espn_game_id"]: g for g in games}
    inj = roster.set_index(["team", "espn_player_id"])[["injury_status", "injury_source", "injury_report_ts", "p_play"]]
    out = proj.join(inj, on=["team", "espn_player_id"])
    unlisted = out["injury_status"].isna()
    out["p_play"] = out["p_play"].where(~unlisted, out["app_share"]).fillna(1.0)
    if BENCH_SCALE_DOWN:
        out = av.scale_bench(out.assign(min_high=np.nan), up=False).drop(columns="min_scale")
    out["opp"] = [gi[g]["away"] if t == gi[g]["home"] else gi[g]["home"] for g, t in zip(out["game_id"], out["team"])]
    out["is_home"] = [t == gi[g]["home"] for g, t in zip(out["game_id"], out["team"])]
    if len(lines):
        ln = lines.drop_duplicates("game_id", keep="last").set_index("game_id")[["spread_home", "total"]]
        out = out.join(ln, on="game_id")
    else:
        out["spread_home"], out["total"] = np.nan, np.nan
    cols = {"run_id": run["run_id"], "run_kind": run["run_kind"], "mode": run["mode"],
            "model_version": run["model_version"], "asof_utc": run["asof_utc"]}
    out = out.assign(**cols)
    out["game_date"] = out["game_date"].dt.date.astype(str)
    keep = (list(cols) + ["game_id", "game_date", "tip_utc", "team", "opp", "is_home", "player_key", "nba_player_id",
                          "espn_player_id", "player_name", "pos_group", "injury_status", "injury_source",
                          "injury_report_ts", "p_play", "confidence", "confidence_reason", "team_changer", "n_hist",
                          "n_season", "games_since_return", "spread_home", "total"] + [f"proj_{c}" for c in PROJ_OUT])
    return out[keep].reset_index(drop=True)
