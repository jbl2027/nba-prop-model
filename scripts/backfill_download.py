"""Resumable raw download for the historical backfill. Runs LOCALLY (stats.nba.com blocks cloud IPs).

    python -m scripts.backfill_download --seasons 2025-26 --stages espn,nba,bio
    python -m scripts.backfill_download --seasons 2024-25,2023-24,2022-23,2021-22 --stages espn,nba,bio,tracking

Every pull goes through rawstore.cached, so an interrupted run resumes where it stopped: finished
items are skipped, failed ones (timeouts, 404s) are logged and retried on the next run.
Stages:
    espn      team schedules (all 30 teams; regular/playoffs/play-in) + game summaries of completed games
    nba       stats.nba.com league game logs (players, teams) + advanced player/team game logs
    bio       ESPN core athlete record for every crosswalk player (birthdate, height, weight, position, draft)
    tracking  stats.nba.com per-game player tracking box scores (RESEARCH ONLY: parity rule 7)
"""
from __future__ import annotations

import argparse
import logging
from pathlib import Path

import pandas as pd
import requests
from nba_api.stats.endpoints import boxscoreplayertrackv3, leaguegamelog, playergamelogs, teamgamelogs

from nbaprops import rawstore
from nbaprops.reference.teams import TEAMS
from nbaprops.sources import espn

log = logging.getLogger("backfill")
LOGS = Path(__file__).resolve().parents[1] / "data" / "logs"
NBA_SEASON_TYPES = ["Regular Season", "PlayIn", "Playoffs"]
ESPN_SEASON_TYPES = [2, 3, 5]


def _try(label: str, fn):
    """Run one cached pull; log and swallow failures so the rest of the stage continues."""
    try:
        return fn()
    except (requests.RequestException, ValueError, KeyError) as e:
        log.warning("FAILED %s: %s", label, e)
        return None


def espn_season(season: str) -> None:
    es = int(season[:4]) + 1
    events = {}
    for tri, (_, espn_id, _, _) in TEAMS.items():
        for st in ESPN_SEASON_TYPES:
            evs = _try(f"espn schedule {es} {st} {tri}",
                       lambda: rawstore.cached("espn/team_schedule", f"{es}_{st}_{espn_id}",
                                               lambda: espn.team_schedule(espn_id, es, st)))
            for e in evs or []:
                g = espn.game_row(e)
                if g["completed"] and g["home"] and g["away"]:
                    events[g["espn_game_id"]] = g
    ids = sorted(events)
    log.info("espn %s: %d completed games", season, len(ids))
    fails = 0
    for i, gid in enumerate(ids):
        if _try(f"espn summary {gid}", lambda: rawstore.cached("espn/summary", gid, lambda: espn.summary(gid))) is None:
            fails += 1
        if (i + 1) % 200 == 0:
            log.info("espn %s summaries %d/%d (failed %d)", season, i + 1, len(ids), fails)
    log.info("espn %s summaries done: %d ok, %d failed", season, len(ids) - fails, fails)
    # Pregame line: pickcenter is often empty for old games; then the core odds list has it.
    n_core = 0
    for gid in ids:
        rec = rawstore.load("espn/summary", gid)
        if not rec or not espn.has_pickcenter_line(rec["payload"]):  # incl. games with no summary
            n_core += 1
            _try(f"espn core odds {gid}", lambda: rawstore.cached("espn/core_odds", gid, lambda: espn.core_odds(gid)))
    log.info("espn %s core odds: %d games needed the core odds list", season, n_core)


def _nba_log(season: str, st: str, mode: str) -> dict | None:
    return _try(f"leaguegamelog {season} {st} {mode}", lambda: rawstore.cached(
        "nba_api/leaguegamelog", f"{season}_{st.replace(' ', '')}_{mode}",
        lambda: leaguegamelog.LeagueGameLog(season=season, season_type_all_star=st,
                                            player_or_team_abbreviation=mode, timeout=60).get_dict()))


def nba_season(season: str) -> None:
    for st in NBA_SEASON_TYPES:
        k = st.replace(" ", "")
        for mode in ("P", "T"):
            _nba_log(season, st, mode)
        _try(f"playergamelogs adv {season} {st}", lambda: rawstore.cached(
            "nba_api/playergamelogs_advanced", f"{season}_{k}",
            lambda: playergamelogs.PlayerGameLogs(season_nullable=season, season_type_nullable=st,
                                                  measure_type_player_game_logs_nullable="Advanced",
                                                  timeout=90).get_dict()))
        _try(f"teamgamelogs adv {season} {st}", lambda: rawstore.cached(
            "nba_api/teamgamelogs_advanced", f"{season}_{k}",
            lambda: teamgamelogs.TeamGameLogs(season_nullable=season, season_type_nullable=st,
                                              measure_type_player_game_logs_nullable="Advanced",
                                              timeout=90).get_dict()))
    log.info("nba %s logs done", season)


def _season_frame(season: str, mode: str, col: str) -> pd.Series:
    vals = []
    for st in NBA_SEASON_TYPES:
        d = _nba_log(season, st, mode)
        if d:
            rs = d["resultSets"][0]
            vals.append(pd.DataFrame(rs["rowSet"], columns=rs["headers"])[col])
    return pd.concat(vals).drop_duplicates() if vals else pd.Series(dtype=object)


def bio_season(season: str) -> None:
    """ESPN core athlete record for every crosswalk player (birthdate, height, weight, position, draft).

    ESPN rather than stats.nba.com CommonPlayerInfo: the daily cloud pipeline can fetch it for new players
    (parity), and stats.nba.com timed out on ~1 in 10 CommonPlayerInfo calls. Not season-specific."""
    px = pd.read_csv(Path(__file__).resolve().parents[1] / "reference" / "player_xwalk.csv",
                     dtype={"espn_player_id": str})
    ids = sorted(px["espn_player_id"].dropna().unique())
    log.info("bio: %d crosswalk players", len(ids))
    for i, eid in enumerate(ids):
        _try(f"espn athlete {eid}", lambda: rawstore.cached("espn/athlete", eid, lambda: espn.athlete(eid)))
        if (i + 1) % 200 == 0:
            log.info("bio %d/%d", i + 1, len(ids))


def tracking_season(season: str) -> None:
    gids = sorted(_season_frame(season, "T", "GAME_ID"))
    log.info("tracking %s: %d games", season, len(gids))
    for i, gid in enumerate(gids):
        _try(f"tracking {gid}", lambda: rawstore.cached(
            "nba_api/boxscoreplayertrackv3", gid,
            lambda: boxscoreplayertrackv3.BoxScorePlayerTrackV3(game_id=gid, timeout=60).get_dict()))
        if (i + 1) % 100 == 0:
            log.info("tracking %s %d/%d", season, i + 1, len(gids))


STAGES = {"espn": espn_season, "nba": nba_season, "bio": bio_season, "tracking": tracking_season}


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--seasons", default="2025-26")
    ap.add_argument("--stages", default="espn,nba,bio")
    args = ap.parse_args()
    LOGS.mkdir(parents=True, exist_ok=True)
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s",
                        handlers=[logging.StreamHandler(), logging.FileHandler(LOGS / "backfill_download.log")])
    for season in args.seasons.split(","):
        for stage in args.stages.split(","):
            log.info("=== %s %s ===", season, stage)
            STAGES[stage](season)


if __name__ == "__main__":
    main()
