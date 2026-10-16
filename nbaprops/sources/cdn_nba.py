"""cdn.nba.com live endpoints (used by the daily cloud pipeline)."""
from __future__ import annotations

from nbaprops import http

BASE = "https://cdn.nba.com/static/json"
SCOREBOARD_URL = f"{BASE}/liveData/scoreboard/todaysScoreboard_00.json"
SCHEDULE_URL = f"{BASE}/staticData/scheduleLeagueV2_1.json"
ODDS_TODAY_URL = f"{BASE}/liveData/odds/odds_todaysGames.json"


def boxscore_url(game_id: str) -> str:
    return f"{BASE}/liveData/boxscore/boxscore_{game_id}.json"


def _json(url: str) -> dict:
    r = http.get(url)
    r.raise_for_status()
    return r.json()


def scoreboard() -> dict:
    return _json(SCOREBOARD_URL)["scoreboard"]


def schedule() -> dict:
    return _json(SCHEDULE_URL)["leagueSchedule"]


def odds_today() -> dict:
    return _json(ODDS_TODAY_URL)


def boxscore(game_id: str) -> dict:
    return _json(boxscore_url(game_id))["game"]


def completed_games(sched: dict) -> list[dict]:
    """Schedule games with gameStatus == 3 (final), in schedule order."""
    return [g for d in sched["gameDates"] for g in d["games"] if g.get("gameStatus") == 3]
