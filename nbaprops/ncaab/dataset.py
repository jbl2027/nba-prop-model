"""NCAAM model dataset (M0, 2026-11-19): one row per completed game with possessions, four factors and the sportsbook
market (closing / opening consensus across real books), built from the Supabase tables the daily job fills (train/serve
parity: ncaab_games, ncaab_team_games, ncaab_lines_hist). Local parquet cache under data/ncaab/.

    python -m nbaprops.ncaab.dataset [--refresh]

Rules (docs/NCAAB_MODEL_PLAN.md):
- Lines: real sportsbooks only. ESPN's pickcenter also lists prediction sites (teamrankings, numberfire, accuscore,
  betegy): those are model projections, never market lines -> excluded. 'consensus' (ESPN's market consensus) is kept
  as a fallback when no named book is there. Closing = median over books of the stored line; opening = median of the
  books' opening numbers (2023-24 onward).
- D1 = a team with >= 10 games in this or last season in our data (ESPN lists D2 / NAIA opponents too); both teams D1 -> `d1`.
- Possessions per team = FGA - OREB + TOV + 0.475 FTA; game possessions = the two teams' average, per 40 minutes
  (overtime scales by 40 / (40 + 5 OT)).
"""
from __future__ import annotations

import argparse
from pathlib import Path

import numpy as np
import pandas as pd

ROOT = Path(__file__).resolve().parents[2]
CACHE = ROOT / "data" / "ncaab"
PREDICTORS = {"teamrankings", "numberfire", "accuscore", "betegy"}
FT_W = 0.475


def pull(refresh: bool = False) -> dict[str, pd.DataFrame]:
    from dotenv import load_dotenv
    load_dotenv(ROOT / ".env")
    from nbaprops import db
    CACHE.mkdir(parents=True, exist_ok=True)
    out = {}
    for t, cols in (("ncaab_games", "*"), ("ncaab_team_games", "*"),
                    ("ncaab_lines_hist", "game_id,provider,spread_home,total,ml_home,ml_away,open_spread_home,open_total"),
                    ("ncaab_teams", "*")):
        f = CACHE / f"{t}.parquet"
        if refresh or not f.exists():
            db.select(t, cols).to_parquet(f)
        out[t] = pd.read_parquet(f)
    return out


def market(lines: pd.DataFrame) -> pd.DataFrame:
    l = lines[~lines.provider.str.lower().isin(PREDICTORS)].copy()
    named = l[l.provider != "consensus"]
    has_named = set(named.game_id)
    l = pd.concat([named, l[(l.provider == "consensus") & ~l.game_id.isin(has_named)]])
    for c in ("spread_home", "total", "ml_home", "ml_away", "open_spread_home", "open_total"):
        l[c] = pd.to_numeric(l[c], errors="coerce")
    l.loc[l.spread_home.abs() > 60, "spread_home"] = np.nan
    l.loc[(l.total < 90) | (l.total > 220), "total"] = np.nan
    g = l.groupby("game_id")
    m = pd.DataFrame({"spread": g.spread_home.median(), "total_line": g.total.median(), "ml_home": g.ml_home.median(),
                      "ml_away": g.ml_away.median(), "open_spread": g.open_spread_home.median(),
                      "open_total": g.open_total.median(), "n_books": g.provider.nunique(),
                      "consensus_only": g.provider.agg(lambda s: set(s) == {"consensus"})})
    return m.reset_index()


def build(refresh: bool = False, tables: dict | None = None, keep_date: str | None = None, save: bool = True) -> pd.DataFrame:
    """tables: pre-loaded tables (the live predictor, nbaprops/ncaab/predict.py); keep_date: also keep that date's
    not-yet-final games (no score; they get predictions, never enter a fit)."""
    t = tables if tables is not None else pull(refresh)
    g = t["ncaab_games"].copy()
    g["game_date"] = pd.to_datetime(g.game_date).dt.date.astype(str)
    final = g.status.eq("STATUS_FINAL") & g.home_score.notna() & g.away_score.notna()
    sched = (g.game_date == keep_date) & ~final & ~g.status.isin(["STATUS_POSTPONED", "STATUS_CANCELED"]) if keep_date else False
    g = g[final | sched].copy()
    g["n_ot"] = pd.to_numeric(g.n_ot, errors="coerce").fillna(0)
    b = t["ncaab_team_games"].copy()
    for c in ("pts", "fgm", "fga", "fg3m", "fg3a", "ftm", "fta", "oreb", "dreb", "ast", "stl", "blk", "tov", "pf"):
        b[c] = pd.to_numeric(b[c], errors="coerce")
    b["poss"] = b.fga - b.oreb + b.tov + FT_W * b.fta
    h = b.rename(columns=lambda c: f"h_{c}" if c not in ("game_id",) else c)
    a = b.rename(columns=lambda c: f"a_{c}" if c not in ("game_id",) else c)
    x = g.merge(h, left_on=["game_id", "home_id"], right_on=["game_id", "h_team_id"], how="left")
    x = x.merge(a, left_on=["game_id", "away_id"], right_on=["game_id", "a_team_id"], how="left")
    x["box"] = x.h_fga.notna() & x.a_fga.notna()
    x["box_ok"] = x.box & (x.h_pts == x.home_score) & (x.a_pts == x.away_score)
    x["minutes"] = 40 + 5 * x.n_ot
    x["poss"] = (x.h_poss + x.a_poss) / 2 * 40 / x.minutes
    x["margin"] = x.home_score - x.away_score
    x["total_pts"] = x.home_score + x.away_score
    # four factors (offense of each side)
    for s, o in (("h", "a"), ("a", "h")):
        x[f"{s}_efg"] = (x[f"{s}_fgm"] + 0.5 * x[f"{s}_fg3m"]) / x[f"{s}_fga"]
        x[f"{s}_tovr"] = x[f"{s}_tov"] / x[f"{s}_poss"]
        x[f"{s}_orbr"] = x[f"{s}_oreb"] / (x[f"{s}_oreb"] + x[f"{o}_dreb"])
        x[f"{s}_ftr"] = x[f"{s}_ftm"] / x[f"{s}_fga"]
        x[f"{s}_ppp"] = x[f"{'home' if s == 'h' else 'away'}_score"] / x[f"{s}_poss"]
    # D1 by schedule volume
    fin = g[g.home_score.notna()]
    tg = pd.concat([fin[["season", "home_id"]].rename(columns={"home_id": "tid"}), fin[["season", "away_id"]].rename(columns={"away_id": "tid"})])
    cnt = tg.groupby(["season", "tid"]).size()
    d1 = set(cnt[cnt >= 10].index)
    d1 |= {(s + 1, tid) for s, tid in d1}           # early season: last season's D1 teams count too
    x["d1"] = [(s, hh) in d1 and (s, aa) in d1 for s, hh, aa in zip(x.season, x.home_id, x.away_id)]
    if "ncaab_lines_hist" in t:
        x = x.merge(market(t["ncaab_lines_hist"]), on="game_id", how="left")
    x["game_date"] = pd.to_datetime(x.game_date).dt.date.astype(str)
    keep = [c for c in x.columns if not c.endswith("_source") and c not in ("source", "h_game_id", "a_game_id")]
    x = x[keep].sort_values(["game_date", "game_id"]).reset_index(drop=True)
    if save:
        x.to_parquet(CACHE / "games_model.parquet")
    return x


if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    ap.add_argument("--refresh", action="store_true")
    df = build(ap.parse_args().refresh)
    print(len(df), "games")
