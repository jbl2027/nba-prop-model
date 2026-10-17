"""Load processed backfill tables (data/processed/) into Supabase. Idempotent upserts; safe to rerun.

    python -m scripts.load_supabase --seasons 2025-26
Requires sql/001_backfill_schema.sql to have been applied once.
"""
from __future__ import annotations

import argparse
import logging
from pathlib import Path

import pandas as pd
import requests

from nbaprops import db

log = logging.getLogger("load")
OUT = Path(__file__).resolve().parents[1] / "data" / "processed"

# table: (conflict key, parquet name)
TABLES = {
    "games": ("game_id", "games"),
    "player_games": ("game_id,espn_player_id", "player_games"),
    "team_games": ("game_id,team", "team_games"),
    "game_lines": ("game_id,source,fetched_at_utc", "game_lines"),
    "team_context": ("game_id,team", "team_context"),
    "data_quality": ("dq_id", "data_quality"),
    "research_player_adv": ("nba_game_id,nba_player_id", "research_player_adv"),
    "research_team_adv": ("nba_game_id,team", "research_team_adv"),
}
ADV_COLS = ["MIN", "OFF_RATING", "DEF_RATING", "NET_RATING", "AST_PCT", "AST_TO", "AST_RATIO", "OREB_PCT",
            "DREB_PCT", "REB_PCT", "TM_TOV_PCT", "EFG_PCT", "TS_PCT", "PACE", "PIE", "POSS"]


def research(df: pd.DataFrame, player: bool, season: str) -> pd.DataFrame:
    cols = ADV_COLS + (["USG_PCT"] if player else [])
    out = df[cols].rename(columns=str.lower)
    out.insert(0, "nba_game_id", df["GAME_ID"])
    if player:
        out.insert(1, "nba_player_id", df["PLAYER_ID"])
    out.insert(2 if player else 1, "team", df["TEAM_ABBREVIATION"])
    out["season"], out["season_type"] = season, df["SEASON_TYPE"]
    return out


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--seasons", default="2025-26")
    args = ap.parse_args()
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")
    s = requests.Session()
    players = pd.read_parquet(OUT / "players.parquet")
    log.info("players: %d", db.upsert("players", players, "nba_player_id", s))
    for season in args.seasons.split(","):
        for table, (key, name) in TABLES.items():
            p = OUT / season / f"{name}.parquet"
            if not p.exists():
                continue
            df = pd.read_parquet(p)
            if table.startswith("research_"):
                df = research(df, table == "research_player_adv", season)
            if table == "data_quality" and df.empty:
                continue
            log.info("%s %s: %d rows", season, table, db.upsert(table, df, key, s))


if __name__ == "__main__":
    main()
