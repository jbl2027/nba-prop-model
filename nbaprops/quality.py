"""Data quality gate for box scores (daily ingest and backfill).

Checks, per team-game:
    no_espn_box                   ESPN summary unavailable (404) after retries
    pts_sum_mismatch              sum of player points != team score
    blank_stats_played_elsewhere  a reference source (nba_api / cdn.nba.com) shows the player with minutes > 0,
                                  but ESPN lists him as DNP, with blank stats, as an id-less row, or not at all

Flow (resolve_game): ESPN -> checks -> retry ESPN -> cdn.nba.com fallback (if reachable) -> else flag.
A flagged team-game keeps dq_flag=True on every one of its player rows: those rows are excluded from
training and grading until fixed (a missing player also biases his teammates' minute and usage shares).
Every issue is returned as a data_quality record (status fixed/open) so nothing is dropped silently.
A missing box score never raises: it is logged and the pipeline moves on.
"""
from __future__ import annotations

import datetime as dt
import logging
import re
from typing import Callable

import requests

from nbaprops.reference.teams import ESPN_ID_TO_TRICODE
from nbaprops.sources import cdn_nba, espn

log = logging.getLogger(__name__)

COMPONENTS = ("min", "fg2m", "fg2a", "fg3m", "fg3a", "ftm", "fta", "oreb", "dreb", "ast", "stl", "blk", "tov",
              "pf", "pts")

_cdn_ok: bool | None = None


def cdn_available() -> bool:
    """Probe cdn.nba.com once per process. A 403 (as seen from GitHub Actions) disables the fallback."""
    global _cdn_ok
    if _cdn_ok is None:
        try:
            _cdn_ok = cdn_nba.http.get(cdn_nba.boxscore_url("0022500500")).status_code == 200
        except requests.RequestException:
            _cdn_ok = False
        log.info("cdn.nba.com fallback %s", "available" if _cdn_ok else "UNAVAILABLE")
    return _cdn_ok


def team_scores(summ: dict) -> dict[str, int]:
    comp = summ["header"]["competitions"][0]
    return {ESPN_ID_TO_TRICODE[c["team"]["id"]]: int(c["score"]) for c in comp["competitors"] if c.get("score")}


def _minutes(iso: str) -> int:
    """cdn 'PT31M33.00S' -> 32, rounded like ESPN's integer minutes."""
    m = re.match(r"PT(\d+)M([\d.]+)S", iso or "")
    return int(round(int(m.group(1)) + float(m.group(2)) / 60)) if m else 0


def parse_cdn_box(game: dict, nba_to_espn: dict[int, str]) -> tuple[list[dict], dict[str, int]]:
    """cdn.nba.com boxscore -> rows in the same schema as espn.parse_boxscore (+ nba_player_id), team scores."""
    rows, scores = [], {}
    for t in (game["homeTeam"], game["awayTeam"]):
        tri = t["teamTricode"]
        scores[tri] = int(t["score"])
        for p in t["players"]:
            s = p["statistics"]
            played = p.get("played") == "1"
            row = {"espn_player_id": nba_to_espn.get(p["personId"]), "nba_player_id": p["personId"],
                   "player_name": p["name"], "team": tri, "jersey": p.get("jerseyNum"),
                   "starter": p.get("starter") == "1", "did_not_play": not played,
                   "dnp_reason": p.get("notPlayingReason")}
            if played:
                row.update({"min": _minutes(s["minutes"]),
                            "fg2m": s["twoPointersMade"], "fg2a": s["twoPointersAttempted"],
                            "fg3m": s["threePointersMade"], "fg3a": s["threePointersAttempted"],
                            "ftm": s["freeThrowsMade"], "fta": s["freeThrowsAttempted"],
                            "oreb": s["reboundsOffensive"], "dreb": s["reboundsDefensive"], "ast": s["assists"],
                            "stl": s["steals"], "blk": s["blocks"], "tov": s["turnovers"],
                            "pf": s["foulsPersonal"], "pts": s["points"]})
            rows.append(row)
    return rows, scores


def check_team_game(rows: list[dict], team: str, score: int | None,
                    ref_minutes: dict[int, float] | None, espn_to_nba: dict[str, int]) -> list[dict]:
    """Issues for one team-game. ref_minutes: nba_player_id -> minutes from a reference source (optional)."""
    issues = []
    played = [r for r in rows if r["team"] == team and not r["did_not_play"]]
    pts = sum(r["pts"] for r in played)
    if score is not None and pts != score:
        issues.append({"check": "pts_sum_mismatch", "nba_player_id": None,
                       "detail": f"player pts sum {pts} != team score {score}"})
    if ref_minutes:
        seen = {espn_to_nba.get(r["espn_player_id"]) for r in played if r["espn_player_id"]}
        for pid, m in ref_minutes.items():
            if m and m > 0 and pid not in seen:
                issues.append({"check": "blank_stats_played_elsewhere", "nba_player_id": int(pid),
                               "detail": f"reference shows {m:.1f} min; ESPN has no stat line"})
    return issues


def _dq(issue: dict, ctx: dict, status: str, resolution: str | None) -> dict:
    now = dt.datetime.now(dt.timezone.utc).isoformat(timespec="seconds")
    pid = issue.get("nba_player_id")
    return {"dq_id": f"{ctx['espn_game_id']}:{issue.get('team') or ''}:{issue['check']}:{pid or ''}",
            "nba_game_id": ctx["nba_game_id"], "espn_game_id": ctx["espn_game_id"], "team": issue.get("team"),
            "nba_player_id": pid, "check": issue["check"], "detail": issue["detail"], "status": status,
            "resolution": resolution, "attempts": ctx["attempts"], "last_checked_utc": now}


def resolve_game(nba_game_id: str | None, espn_game_id: str, get_summary: Callable[[bool], dict],
                 nba_to_espn: dict[int, str], ref_minutes: dict[str, dict[int, float]] | None = None,
                 get_cdn: Callable[[], dict] | None = None, retries: int = 1,
                 espn_aliases: dict[str, int] | None = None) -> dict:
    """Run the gate for one game.

    get_summary(refresh) returns the ESPN summary (refresh=True forces a re-download).
    ref_minutes: team -> {nba_player_id: minutes} from an independent source, if available.
    get_cdn() returns the cdn.nba.com boxscore 'game' dict; used only if cdn_available().
    Returns {"rows": player rows with source + dq_flag, "summary": ESPN summary or None,
             "cdn": cdn game or None, "team_source": team -> "espn"/"cdn", "dq": data_quality records}.
    """
    espn_to_nba = {**(espn_aliases or {}), **{v: k for k, v in nba_to_espn.items()}}
    ctx = {"nba_game_id": nba_game_id, "espn_game_id": espn_game_id, "attempts": 0}
    summ, rows, issues = None, [], []
    for attempt in range(retries + 1):
        ctx["attempts"] = attempt + 1
        try:
            summ = get_summary(attempt > 0)
        except requests.HTTPError as e:
            summ = None
            issues = [{"check": "no_espn_box", "team": None, "nba_player_id": None, "detail": str(e)[:200]}]
            continue
        rows = espn.parse_boxscore(summ)
        scores = team_scores(summ)
        issues = []
        for team in scores:
            for i in check_team_game(rows, team, scores[team], (ref_minutes or {}).get(team), espn_to_nba):
                issues.append({**i, "team": team})
        if not issues:
            break

    for r in rows:
        r.update(source="espn", dq_flag=False, nba_player_id=espn_to_nba.get(r["espn_player_id"]))
    if not issues:
        return {"rows": rows, "summary": summ, "cdn": None, "dq": [],
                "team_source": {t: "espn" for t in team_scores(summ)}}

    bad_teams = {i["team"] for i in issues}  # None = whole game (no ESPN box)
    fixed: set = set()
    cdn_game = None
    if get_cdn is not None and cdn_available():
        try:
            cdn_game = get_cdn()
            c_rows, c_scores = parse_cdn_box(cdn_game, nba_to_espn)
            for team in (set(c_scores) if None in bad_teams else bad_teams):
                if not check_team_game(c_rows, team, c_scores.get(team), (ref_minutes or {}).get(team),
                                       espn_to_nba):
                    rows = [r for r in rows if r["team"] != team] + \
                           [{**r, "source": "cdn", "dq_flag": False} for r in c_rows if r["team"] == team]
                    fixed.add(team)
            if None in bad_teams and fixed == set(c_scores):
                fixed.add(None)
        except (requests.RequestException, KeyError, ValueError) as e:
            log.warning("cdn fallback failed for %s: %s", nba_game_id, e)

    dq = []
    for i in issues:
        ok = i["team"] in fixed
        dq.append(_dq(i, ctx, "fixed" if ok else "open", "cdn" if ok else None))
        if not ok:
            log.warning("DQ %s %s %s: %s", nba_game_id, i["team"], i["check"], i["detail"])
    for r in rows:
        if r["team"] in bad_teams - fixed or None in bad_teams - fixed:
            r["dq_flag"] = True
    teams = set(team_scores(summ)) if summ else {r["team"] for r in rows}
    team_source = {t: ("cdn" if t in fixed else "espn") for t in teams}
    return {"rows": rows, "summary": summ, "cdn": cdn_game if fixed else None, "dq": dq, "team_source": team_source}
