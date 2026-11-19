"""NCAAM player box scores (sportsdataverse releases, ESPN data) -> data/raw/ncaab/player_box_<season>.parquet (slim).
Used for roster continuity (M2, nbaprops/ncaab/roster.py). The current season is re-downloaded every run.
    python -m scripts.ncaab_players [--seasons 2018-2027]"""
from __future__ import annotations

import argparse
import io

import pandas as pd
import requests

from scripts.ncaab import RAW, SDV, current_season, parse_seasons

COLS = ["game_id", "season", "game_date", "athlete_id", "athlete_display_name", "team_id", "minutes", "starter",
        "did_not_play", "points"]


def fetch(season: int) -> pd.DataFrame:
    p = RAW / f"player_box_{season}.parquet"
    if p.exists() and season < current_season():
        return pd.read_parquet(p)
    r = requests.get(f"{SDV}/espn_mens_college_basketball_player_boxscores/player_box_{season}.parquet", timeout=300)
    r.raise_for_status()
    df = pd.read_parquet(io.BytesIO(r.content))
    df = df[[c for c in COLS if c in df.columns]].copy()
    for c in ("game_id", "athlete_id", "team_id"):     # some seasons store ids as floats ('4397329.0')
        df[c] = df[c].astype(str).str.replace(r"\.0$", "", regex=True)
    df["minutes"] = pd.to_numeric(df["minutes"], errors="coerce")
    RAW.mkdir(parents=True, exist_ok=True)
    df.to_parquet(p)
    return df


if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    ap.add_argument("--seasons", default="2018-2027")
    for s in parse_seasons(ap.parse_args().seasons):
        d = fetch(s)
        print(s, len(d), "rows", d.game_id.nunique(), "games", d.athlete_id.nunique(), "players")
