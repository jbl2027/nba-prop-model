"""Milestone 5 P(play): injury-report status -> logistic model (spec Section 3 strata), shared by the backtests
(scripts/pplay_model.py, scripts/pplay_runtime.py) and live runs (NBAPROPS_PPLAY=m5).

Features per report-listed player: status intercept + per-status effects of prior-10-game mpg >= 20, reason type
(rest / other vs injury), days listed with the same status (1-2 / 3-6 / 7+ vs 0) and, for the hours-aware model,
hours between the report and tip (2-6 / 6-12 / 12+ vs < 2). Live coefficients: reference/pplay_runtime.json (the
hours-aware model chosen on 2022-23 for both run times, refit on 2021-26). Players not on the report keep the
appearance share; ESPN-roster-flag statuses (teams the report does not cover yet) keep the placeholder table,
as the model never saw them.

Live days listed: the player's status on his team's previous games this season, from the stored injury_reports
rows (last row stamped <= that game's tip - 60, i.e. the pre-tip run's report); replays use the local backfill's
tip-60 reports (data/processed/<season>/injury_asof.parquet) when present.
"""
from __future__ import annotations

import datetime as dt
import json
from pathlib import Path
from zoneinfo import ZoneInfo

import numpy as np
import pandas as pd

REF = Path(__file__).resolve().parents[1] / "reference"
PROCESSED = Path(__file__).resolve().parents[1] / "data" / "processed"
ET = ZoneInfo("America/New_York")
STATUSES = ["Available", "Probable", "Questionable", "Doubtful", "Out"]
DAYS = [(0, 0, "0"), (1, 2, "1-2"), (3, 6, "3-6"), (7, 10_000, "7+")]
HOURS = [(0, 2, "<2h"), (2, 6, "2-6h"), (6, 12, "6-12h"), (12, 1000, "12h+")]


def reason_type(r: str | None) -> str:
    r = r if isinstance(r, str) else ""
    if "Injury Management" in r or r.strip().startswith("Rest"):
        return "rest"
    if r.startswith(("Injury/Illness", "Concussion", "Return to Competition", "Health and Safety")):
        return "injury"
    return "other"


def days_bucket(d: int) -> str:
    return next(lab for lo, hi, lab in DAYS if lo <= d <= hi)


def hours_bucket(h: float) -> str:
    return next(lab for lo, hi, lab in HOURS if lo <= h < hi)


def design(d: pd.DataFrame) -> tuple[np.ndarray, list[str]]:
    """Per-status intercept + per-status effects (mpg>=20, reason rest/other vs injury, days buckets vs 0)."""
    cols, names = [], []
    for s in STATUSES:
        is_s = (d["status"] == s).to_numpy(float)
        feats = {"": np.ones(len(d)), "mpg20": d["mpg20"].to_numpy(float),
                 "rest": (d["rtype"] == "rest").to_numpy(float), "other": (d["rtype"] == "other").to_numpy(float)}
        feats.update({f"days {lab}": (d["dbucket"] == lab).to_numpy(float) for _, _, lab in DAYS[1:]})
        for k, v in feats.items():
            cols.append(is_s * v)
            names.append(f"{s}{' x ' + k if k else ''}")
    return np.column_stack(cols), names


def design_h(x: pd.DataFrame) -> tuple[np.ndarray, list[str]]:
    """design() + per-status hours-before-tip buckets (the hours-aware model)."""
    X, names = design(x)
    cols, extra = [X], []
    for s in STATUSES:
        is_s = (x["status"] == s).to_numpy(float)
        for _, _, lab in HOURS[1:]:
            cols.append((is_s * (x["hbucket"] == lab).to_numpy(float))[:, None])
            extra.append(f"{s} x hours {lab}")
    return np.hstack(cols), names + extra


def predict(X: np.ndarray, b: np.ndarray) -> np.ndarray:
    return 1 / (1 + np.exp(-X @ b))


class Model:
    def __init__(self, path: Path = REF / "pplay_runtime.json"):
        cfg = json.loads(Path(path).read_text())
        if "coef" not in cfg:
            raise RuntimeError(f"{path.name} has no live coefficients: run python -m scripts.pplay_runtime")
        self.names, self.coef = cfg["features"], np.asarray(cfg["coef"], float)

    def p(self, x: pd.DataFrame) -> np.ndarray:
        X, names = design_h(x)
        if names != self.names:
            raise RuntimeError("P(play) design does not match the stored coefficients")
        return predict(X, self.coef)


def _tip_et(tip_utc) -> pd.Series:
    return pd.to_datetime(pd.Series(tip_utc), utc=True).dt.tz_convert(ET).dt.tz_localize(None)


def prior_statuses(store, hist_games: pd.DataFrame, season: str, replay: bool) -> pd.DataFrame:
    """(game_id, team, player_key, status): each earlier game's last report row stamped <= tip - 60."""
    from nbaprops.structural import player_key
    g = hist_games[hist_games["season"] == season][["game_id", "game_date", "tip_utc", "home", "away"]].copy()
    if not len(g):
        return pd.DataFrame(columns=["game_id", "team", "player_key", "status"])
    p = PROCESSED / season / "injury_asof.parquet"
    if replay and p.exists():
        a = pd.read_parquet(p, columns=["game_id", "team", "nba_player_id", "status"]).dropna(subset=["nba_player_id"])
        a = a[a["game_id"].isin(g["game_id"])]
        a["player_key"] = player_key(a["nba_player_id"], pd.Series([None] * len(a), index=a.index))
        return a[["game_id", "team", "player_key", "status"]].drop_duplicates(["game_id", "team", "player_key"])
    r = store.read("injury_reports", "report_ts,game_date,team,status,espn_player_id,nba_player_id",
                   {"game_date": f"gte.{g['game_date'].astype(str).min()}"})
    if not len(r):
        return pd.DataFrame(columns=["game_id", "team", "player_key", "status"])
    r = r.dropna(subset=["espn_player_id"])
    long = pd.concat([g.assign(team=g["home"]), g.assign(team=g["away"])])[["game_id", "game_date", "tip_utc", "team"]]
    long["game_date"] = long["game_date"].astype(str).str[:10]
    r["game_date"] = r["game_date"].astype(str).str[:10]
    r = r.merge(long, on=["game_date", "team"])
    cutoff = _tip_et(r["tip_utc"]).to_numpy() - np.timedelta64(60, "m")
    r = r[pd.to_datetime(r["report_ts"]).to_numpy() <= cutoff]
    r["player_key"] = player_key(pd.to_numeric(r["nba_player_id"], errors="coerce"), r["espn_player_id"])
    r = r.sort_values("report_ts").drop_duplicates(["game_id", "player_key"], keep="last")
    return r[["game_id", "team", "player_key", "status"]]


def days_listed(rows: pd.DataFrame, prior: pd.DataFrame, hist_games: pd.DataFrame) -> np.ndarray:
    """Days since the current status started: consecutive earlier team games (this season) with the same status."""
    games = hist_games[["game_id", "game_date", "home", "away"]].copy()
    games["game_date"] = pd.to_datetime(games["game_date"])
    team_games = {t: grp.sort_values("game_date", ascending=False)
                  for t, grp in pd.concat([games.assign(team=games["home"]), games.assign(team=games["away"])]).groupby("team")}
    st = {(a, b): c for a, b, c in zip(prior["game_id"], prior["player_key"], prior["status"])}
    out = np.zeros(len(rows))
    for i, r in enumerate(rows.itertuples(index=False)):
        tg = team_games.get(r.team)
        if tg is None:
            continue
        start = pd.Timestamp(r.game_date)
        for gid, gd in zip(tg["game_id"], tg["game_date"]):
            if gd >= pd.Timestamp(r.game_date):
                continue
            if st.get((gid, r.player_key)) != r.status:
                break
            start = gd
        out[i] = (pd.Timestamp(r.game_date) - start).days
    return out


def apply(roster: pd.DataFrame, proj: pd.DataFrame, games: list[dict], hist_games: pd.DataFrame,
          prior: pd.DataFrame, model: Model) -> pd.DataFrame:
    """roster with p_play from the model for official-report rows (others unchanged); adds pplay_source."""
    r = roster.copy()
    r["pplay_source"] = np.where(r["injury_status"].notna(), "placeholder", None)
    listed = (r["injury_source"] == "official_report") & r["injury_status"].isin(STATUSES)
    if not listed.any():
        return r
    tip = {g["espn_game_id"]: g["tip_utc"] for g in games}
    gdate = {g["espn_game_id"]: g["game_date"] for g in games}
    p = proj.drop_duplicates(["team", "espn_player_id"]).set_index(["team", "espn_player_id"])
    x = r[listed].join(p[["game_id", "player_key", "mpg10"]], on=["team", "espn_player_id"])
    x = x[x["game_id"].notna()]
    if not len(x):
        return r
    x = x.assign(status=x["injury_status"], game_date=x["game_id"].map(gdate))
    x["mpg20"] = (x["mpg10"] >= 20).astype(int)
    x["rtype"] = x["injury_reason"].map(reason_type)
    x["dbucket"] = [days_bucket(int(v)) for v in days_listed(x, prior, hist_games)]
    hours = ((_tip_et(x["game_id"].map(tip)).to_numpy() - pd.to_datetime(x["injury_report_ts"]).to_numpy())
             / np.timedelta64(1, "h"))
    x["hbucket"] = [hours_bucket(h) if np.isfinite(h) and h >= 0 else None for h in hours]
    r.loc[x.index, "p_play"] = model.p(x)
    r.loc[x.index, "pplay_source"] = "m5"
    return r
