"""NCAAM live predictions (M4, 2026-11-19): today's D1 v D1 games -> ncaab_predictions (sql/048).
Same model as the backtests (train/serve parity): this season's ratings walk from the frozen end-of-last-season prior
(reference/ncaab_prior_2026.json), roster features from player box scores (sportsdataverse, scripts/ncaab_players.py),
point-in-time features, frozen LightGBM residual models (reference/ncaab_lgb_*.txt). Only games before today's date
enter any fit. The paper-bet rules run in SQL at 10 AM ET (sql/048) on the stored predictions.
    python -m scripts.ncaab predict [--date D] [--dry-run]"""
from __future__ import annotations

import datetime as dt
import json
from pathlib import Path

import lightgbm as lgb
import numpy as np
import pandas as pd

from . import dataset, features, ratings, roster

ROOT = Path(__file__).resolve().parents[2]
REF = ROOT / "reference"
SEASON = 2027


def load_tables(season: int = SEASON) -> dict[str, pd.DataFrame]:
    from nbaprops import db
    g = db.select("ncaab_games", "*", {"season": f"in.({season - 1},{season})"})
    ids = g.loc[g.season == season, "game_id"].astype(str).tolist()
    tg = pd.concat([db.select("ncaab_team_games", "*", {"game_id": f"in.({','.join(ids[i:i + 150])})"})
                    for i in range(0, len(ids), 150)], ignore_index=True)
    return {"ncaab_games": g, "ncaab_team_games": tg}


def team_ratings(end: dict, x: pd.DataFrame, day: dt.date, version: str) -> pd.DataFrame:
    """Ratings after every game before `day` (KenPom-style: adjusted offense / defense per 100 possessions, tempo)."""
    fin = x[x.home_score.notna()]
    tg = pd.concat([fin[["home_id", "margin"]].rename(columns={"home_id": "team_id"}).assign(w=lambda z: z.margin > 0),
                    fin[["away_id", "margin"]].rename(columns={"away_id": "team_id"}).assign(w=lambda z: z.margin < 0)])
    rec = tg.groupby("team_id").agg(games=("w", "size"), wins=("w", "sum"))
    rows = [{"team_id": t, "adj_o": end["mu"] + end["O"][t], "adj_d": end["mu"] - end["D"][t],
             "tempo": end["mu_p"] + end["P"].get(t, 0.0), "net": end["O"][t] + end["D"][t]} for t in end["O"] if t in rec.index]
    r = pd.DataFrame(rows).join(rec, on="team_id")
    r["losses"] = r.games - r.wins
    r["season"] = SEASON; r["as_of"] = str(day); r["version"] = version
    for c in ("adj_o", "adj_d", "tempo", "net"):
        r[c] = r[c].astype(float).round(2)
    return r[["season", "as_of", "team_id", "adj_o", "adj_d", "tempo", "net", "games", "wins", "losses", "version"]]


def store_ratings(r: pd.DataFrame) -> int:
    from nbaprops import db
    if r is None or r.empty:
        return 0
    db.upsert("ncaab_team_ratings", r.astype({"games": int, "wins": int, "losses": int}), "season,as_of,team_id")
    return len(r)


def predict(day: dt.date, tables: dict | None = None, roster_frame: pd.DataFrame | None = None,
            with_ratings: bool = False):
    rules = json.loads((REF / "ncaab_rules.json").read_text())
    prior = json.loads((REF / "ncaab_prior_2026.json").read_text())
    p = ratings.Params(**rules["ratings"])
    t = tables if tables is not None else load_tables()
    xa = dataset.build(tables=t, keep_date=str(day), save=False)
    xa = xa[xa.game_date <= str(day)]
    x = xa[(xa.season == SEASON) & xa.d1]
    if roster_frame is None:
        from scripts.ncaab_players import fetch
        for s in (SEASON - 1, SEASON):
            fetch(s)
        roster_frame = roster.season_features(SEASON)
    pred, end = ratings.season_walk(x, prior, p, None)
    rt = team_ratings(end, x, day, rules["version"])
    xp = x.merge(pred, on="game_id")
    f = features.build(xp, roster_frame, home_games=xa)
    today = f[f.game_date == str(day)].copy()
    if today.empty:
        return (today, rt) if with_ratings else today
    cols = rules["features"]
    for name, base, out in (("margin", "pred_margin", "model_margin"), ("total", "pred_total", "model_total")):
        m = lgb.Booster(model_file=str(REF / f"ncaab_lgb_{name}.txt"))
        today[out] = today[base] + m.predict(today[cols])
    out = today[["game_id", "game_date", "home_id", "away_id", "neutral_site", "model_margin", "model_total",
                 "pred_margin", "pred_total", "n_fit_games"]].rename(columns={"pred_margin": "ratings_margin",
                                                                             "pred_total": "ratings_total"})
    return (out, rt) if with_ratings else out


def store(df: pd.DataFrame) -> int:
    from nbaprops import db
    if df.empty:
        return 0
    rules = json.loads((REF / "ncaab_rules.json").read_text())
    out = df.assign(version=rules["version"], created_utc=dt.datetime.now(dt.timezone.utc).isoformat())
    out["neutral_site"] = out.neutral_site.fillna(False).astype(bool)
    for c in ("model_margin", "model_total", "ratings_margin", "ratings_total"):
        out[c] = out[c].astype(float).round(3)
    out["n_fit_games"] = out.n_fit_games.astype(int)
    db.insert_ignore("ncaab_predictions", out, "game_id")      # first prediction before tip is the record
    return len(out)
