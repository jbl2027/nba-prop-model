"""NCAAM roster continuity (M2, 2026-11-19): point-in-time, per team-game, AFTER that game (the ratings walk applies a
game's values only to later dates):
  rp   = share of the team's LAST-season player minutes belonging to players who have played for it this season so far
         (returning production; transfers out / graduated players never show up, so rp stays low)
  tin  = incoming transfers seen so far: {previous team: their last-season minutes as a share of THIS team's last-season
         minutes} (the ratings walk turns it into a rating with the previous team's end-of-season ratings)
Source: player box scores (scripts/ncaab_players.py). Players with 0 / missing minutes don't count as seen."""
from __future__ import annotations

from pathlib import Path

import pandas as pd

RAW = Path(__file__).resolve().parents[2] / "data" / "raw" / "ncaab"


def load(season: int) -> pd.DataFrame:
    p = RAW / f"player_box_{season}.parquet"
    if not p.exists():
        return pd.DataFrame(columns=["game_id", "game_date", "athlete_id", "team_id", "minutes"])
    d = pd.read_parquet(p)
    d = d[d.minutes.fillna(0) > 0].copy()
    for c in ("game_id", "athlete_id", "team_id"):     # some seasons store ids as floats ('4397329.0')
        d[c] = d[c].astype(str).str.replace(r"\.0$", "", regex=True)
    d["game_date"] = pd.to_datetime(d.game_date).dt.date.astype(str)
    return d[["game_id", "game_date", "athlete_id", "team_id", "minutes"]]


def season_features(season: int) -> pd.DataFrame:
    cur, prev = load(season), load(season - 1)
    pm = prev.groupby(["team_id", "athlete_id"]).minutes.sum()
    ptot = prev.groupby("team_id").minutes.sum()
    main = prev.groupby(["athlete_id", "team_id"]).minutes.sum().reset_index().sort_values("minutes")
    main = main.drop_duplicates("athlete_id", keep="last").set_index("athlete_id")        # last season's main team + minutes
    pm_d = {t: g.droplevel(0).to_dict() for t, g in pm.groupby(level=0)}
    rows = []
    for t, g in cur.groupby("team_id"):
        tot = ptot.get(t, 0.0)
        mine = pm_d.get(t, {})
        seen, rp_num, tin = set(), 0.0, {}
        order = g[["game_id", "game_date"]].drop_duplicates().sort_values(["game_date", "game_id"])
        by_game = {k: v.athlete_id.tolist() for k, v in g.groupby("game_id")}
        for gid, gd in order.itertuples(index=False):
            for a in by_game[gid]:
                if a in seen:
                    continue
                seen.add(a)
                if a in mine:
                    rp_num += mine[a]
                elif a in main.index and tot > 0:
                    pt, mins = main.at[a, "team_id"], main.at[a, "minutes"]
                    if pt != t:
                        tin[pt] = tin.get(pt, 0.0) + mins / tot
            rows.append({"season": season, "team_id": t, "game_id": gid, "game_date": gd,
                         "rp": rp_num / tot if tot > 0 else None, "tin": dict(tin), "has_prev": tot > 0})
    return pd.DataFrame(rows)


def features(seasons: list[int]) -> pd.DataFrame:
    return pd.concat([season_features(s) for s in seasons], ignore_index=True)
