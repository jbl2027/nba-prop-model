"""ESPN public site/core APIs: the daily cloud data source (schedule, box scores, spreads/totals).

cdn.nba.com returned 403 from GitHub Actions, so ESPN is primary; cdn.nba.com is only the data
quality gate's box-score fallback where it is reachable (nbaprops/quality.py).
"""
from __future__ import annotations

import datetime as dt

from nbaprops import http
from nbaprops.reference.teams import ESPN_ID_TO_TRICODE

SITE = "https://site.api.espn.com/apis/site/v2/sports/basketball/nba"
CORE = "https://sports.core.api.espn.com/v2/sports/basketball/leagues/nba"

# ESPN season types: 1 preseason, 2 regular season, 3 postseason, 5 play-in.
SEASON_TYPES = {1: "preseason", 2: "regular", 3: "playoffs", 5: "playin"}


def _json(url: str, **params) -> dict:
    r = http.get(url, params=params or None)
    r.raise_for_status()
    return r.json()


def scoreboard(yyyymmdd: str) -> dict:
    return _json(f"{SITE}/scoreboard", dates=yyyymmdd, limit=100)


def summary(event_id: str) -> dict:
    return _json(f"{SITE}/summary", event=event_id)


def core_odds(event_id: str) -> list[dict]:
    return _json(f"{CORE}/events/{event_id}/competitions/{event_id}/odds").get("items", [])


def team_schedule(espn_team_id: str, season: int, seasontype: int) -> list[dict]:
    """season = ESPN end year (2026 for 2025-26)."""
    return _json(f"{SITE}/teams/{espn_team_id}/schedule", season=season, seasontype=seasontype).get("events", [])


def team_roster(espn_team_id: str) -> list[dict]:
    return _json(f"{SITE}/teams/{espn_team_id}/roster").get("athletes", [])


def athlete(espn_player_id: str) -> dict:
    """Core athlete record: dateOfBirth, height (in), weight (lb), position, draft {year, round, selection}."""
    return _json(f"{CORE}/athletes/{espn_player_id}")


def search_players(query: str, limit: int = 10) -> list[dict]:
    """ESPN athlete search (finds players not on any current ESPN roster, e.g. camp/two-way).

    Returns NBA and NBA summer-league athletes; ESPN athlete ids are shared across leagues.
    Each item gets "_league" set to the league slug.
    """
    d = _json("https://site.web.api.espn.com/apis/common/v3/search", query=query, type="player", limit=limit)
    out = []
    for i in d.get("items", []):
        lg = i.get("league") or i.get("defaultLeagueSlug") or ""
        if lg == "nba" or lg.startswith("nba-summer"):
            out.append({**i, "_league": lg})
    return out


def game_row(event: dict) -> dict:
    """Flatten a scoreboard/schedule event into one game row (tricodes, UTC tip time, status)."""
    comp = event["competitions"][0]
    side = {c["homeAway"]: c for c in comp["competitors"]}

    def score(c: dict):
        s = c.get("score")
        if isinstance(s, dict):
            s = s.get("value")
        return int(float(s)) if s not in (None, "") else None

    status = (comp.get("status") or event.get("status") or {}).get("type", {})
    # Scoreboard events carry season.type; team-schedule events carry seasonType.type instead.
    stype = (event.get("seasonType") or {}).get("type") or (event.get("season") or {}).get("type")
    return {
        "espn_game_id": event["id"],
        "tip_utc": event["date"],
        "season_type": SEASON_TYPES.get(int(stype), str(stype)) if stype else None,
        "home": ESPN_ID_TO_TRICODE.get(side["home"]["team"]["id"]),
        "away": ESPN_ID_TO_TRICODE.get(side["away"]["team"]["id"]),
        "home_score": score(side["home"]),
        "away_score": score(side["away"]),
        "completed": bool(status.get("completed")),
    }


def tip_date_et(tip_utc: str) -> dt.date:
    from zoneinfo import ZoneInfo
    t = dt.datetime.fromisoformat(tip_utc.replace("Z", "+00:00"))
    return t.astimezone(ZoneInfo("America/New_York")).date()


def _made_att(s: str) -> tuple[int, int]:
    m, a = s.split("-")
    return int(m), int(a)


def parse_boxscore(summ: dict) -> list[dict]:
    """Player rows with box-score components from a game summary. DNP players are kept (minutes 0)."""
    rows = []
    for team_block in summ["boxscore"].get("players", []):
        tri = ESPN_ID_TO_TRICODE.get(team_block["team"]["id"])
        for st in team_block["statistics"]:
            keys = st["keys"]
            for a in st["athletes"]:
                ath = a["athlete"]
                row = {
                    # ESPN occasionally lists a DNP placeholder with no id (shortName only).
                    "espn_player_id": ath.get("id"),
                    "player_name": ath.get("displayName") or ath.get("shortName"),
                    "team": tri,
                    "jersey": ath.get("jersey"),
                    "starter": bool(a.get("starter")),
                    # "--" minutes = listed but never entered (seen once in 2025-26, all-zero line)
                    "did_not_play": (bool(a.get("didNotPlay")) or not a.get("stats")
                                     or a["stats"][keys.index("minutes")] == "--"),
                    "dnp_reason": a.get("reason") if a.get("didNotPlay") else None,
                }
                if not row["did_not_play"]:
                    v = dict(zip(keys, a["stats"]))
                    fgm, fga = _made_att(v["fieldGoalsMade-fieldGoalsAttempted"])
                    fg3m, fg3a = _made_att(v["threePointFieldGoalsMade-threePointFieldGoalsAttempted"])
                    ftm, fta = _made_att(v["freeThrowsMade-freeThrowsAttempted"])
                    row.update({
                        "min": int(v["minutes"]),
                        "fg2m": fgm - fg3m, "fg2a": fga - fg3a, "fg3m": fg3m, "fg3a": fg3a,
                        "ftm": ftm, "fta": fta,
                        "oreb": int(v["offensiveRebounds"]), "dreb": int(v["defensiveRebounds"]),
                        "ast": int(v["assists"]), "stl": int(v["steals"]), "blk": int(v["blocks"]),
                        "tov": int(v["turnovers"]), "pf": int(v["fouls"]), "pts": int(v["points"]),
                    })
                rows.append(row)
    return rows


def _is_pregame(p: dict) -> bool:
    name = (p.get("provider") or {}).get("name", "")
    return "live" not in name.lower() and p.get("spread") is not None and p.get("overUnder") is not None


def has_pickcenter_line(summ: dict) -> bool:
    return any(_is_pregame(p) for p in summ.get("pickcenter") or [])


def pregame_line(event_id: str, summ: dict | None = None, get_core=None) -> dict | None:
    """Best available pregame spread/total for an event, or None.

    Tries summary.pickcenter first, then the core odds list (get_core() -> items; default: live fetch).
    In-game ("Live") providers are skipped.
    Historical values are untimestamped (probably closing lines): see "Known leaks" in CLAUDE.md.
    Live values must be stored as snapshots with fetch timestamps.
    """
    summ = summ or summary(event_id)
    for p in summ.get("pickcenter") or []:
        if _is_pregame(p):
            return {"source": "espn_pickcenter", "provider": p["provider"].get("name"),
                    "spread": p["spread"], "total": p["overUnder"], "details": p.get("details")}
    for p in (get_core or (lambda: core_odds(event_id)))():
        if _is_pregame(p):
            return {"source": "espn_core", "provider": p["provider"].get("name"),
                    "spread": p["spread"], "total": p["overUnder"], "details": p.get("details")}
    return None
