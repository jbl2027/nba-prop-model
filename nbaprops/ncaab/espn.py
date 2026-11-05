"""ESPN men's college basketball: scoreboard (games, scores, neutral site, DraftKings line), summary (team box score,
pickcenter) and core odds (historical lines, some with the opening number). Same free endpoints as the NBA source."""
from __future__ import annotations

import datetime as dt
import re
from zoneinfo import ZoneInfo

from nbaprops import http

SITE = "https://site.api.espn.com/apis/site/v2/sports/basketball/mens-college-basketball"
CORE = "https://sports.core.api.espn.com/v2/sports/basketball/leagues/mens-college-basketball"
ET = ZoneInfo("America/New_York")
D1 = "50"     # ESPN group id for all of Division I


def _json(url: str, **params) -> dict:
    r = http.get(url, params=params or None)
    r.raise_for_status()
    return r.json()


def scoreboard(day: dt.date) -> dict:
    return _json(f"{SITE}/scoreboard", dates=day.strftime("%Y%m%d"), groups=D1, limit=500)


def teams() -> list[dict]:
    """Every Division I team (one request, ~362 teams)."""
    d = _json(f"{SITE}/teams", groups=D1, limit=1000)
    return [{"espn_team_id": t["team"]["id"], "display_name": t["team"].get("displayName"),
             "location": t["team"].get("location"), "name": t["team"].get("name"),
             "abbreviation": t["team"].get("abbreviation"), "conference_id": None}
            for t in d["sports"][0]["leagues"][0]["teams"]]


def summary(event_id: str) -> dict:
    return _json(f"{SITE}/summary", event=event_id)


def core_odds(event_id: str) -> list[dict]:
    return _json(f"{CORE}/events/{event_id}/competitions/{event_id}/odds").get("items", [])


def et_date(tip_utc: str) -> dt.date:
    return dt.datetime.fromisoformat(tip_utc.replace("Z", "+00:00")).astimezone(ET).date()


def season_of(day: dt.date) -> int:
    """ESPN season year: 2027 = the 2026-27 season (Nov-Apr)."""
    return day.year + 1 if day.month >= 7 else day.year


def game_rows(sb: dict) -> tuple[list[dict], list[dict], list[dict]]:
    """(games, teams, lines) from a scoreboard response."""
    games, teams, lines = [], {}, []
    for e in sb.get("events") or []:
        c = e["competitions"][0]
        side = {t["homeAway"]: t for t in c["competitors"]}
        if "home" not in side or "away" not in side:
            continue
        st = c["status"]["type"]
        tip = e["date"]
        for t in side.values():
            tm = t["team"]
            teams[tm["id"]] = {"espn_team_id": tm["id"], "display_name": tm.get("displayName") or tm.get("name"),
                               "location": tm.get("location"), "name": tm.get("name"),
                               "abbreviation": tm.get("abbreviation"), "conference_id": tm.get("conferenceId")}
        final = bool(st.get("completed"))
        period = c["status"].get("period") or 0
        games.append({"game_id": e["id"], "season": season_of(et_date(tip)), "season_type": e.get("season", {}).get("type"),
                      "game_date": str(et_date(tip)), "tip_utc": tip, "home_id": side["home"]["team"]["id"],
                      "away_id": side["away"]["team"]["id"], "neutral_site": c.get("neutralSite"),
                      "conference_game": c.get("conferenceCompetition"), "venue_id": (c.get("venue") or {}).get("id"),
                      "home_score": int(side["home"]["score"]) if final and side["home"].get("score") else None,
                      "away_score": int(side["away"]["score"]) if final and side["away"].get("score") else None,
                      "n_ot": max(int(period) - 2, 0) if final else None, "status": st.get("name"),
                      "notes": "; ".join(n.get("headline", "") for n in c.get("notes") or []) or None, "source": "espn"})
        for o in c.get("odds") or []:
            if "live" in ((o.get("provider") or {}).get("name") or "").lower():
                continue
            lines.append(_line(e["id"], o, "scoreboard"))
    return games, list(teams.values()), [ln for ln in lines if ln]


def _num(x):
    try:
        return float(x) if x not in (None, "", "OFF") else None
    except (TypeError, ValueError):
        return None


def _ml(side: dict | None):
    if not side:
        return None
    v = side.get("moneyLine")
    if v is None:
        v = ((side.get("current") or {}).get("moneyLine") or {}).get("american")
    try:
        return int(float(str(v).replace("+", ""))) if v not in (None, "", "OFF", "EVEN") else (100 if v == "EVEN" else None)
    except (TypeError, ValueError):
        return None


def _line(game_id: str, o: dict, source: str) -> dict | None:
    """One pregame line from a pickcenter / core odds / scoreboard item. ESPN's `spread` is the home team's number."""
    spread, total = _num(o.get("spread")), _num(o.get("overUnder"))
    if spread is None and total is None:
        return None
    op = o.get("open") or {}
    hto = o.get("homeTeamOdds") or {}
    open_spread = _num(((hto.get("open") or {}).get("pointSpread") or {}).get("american")) if isinstance(hto.get("open"), dict) else None
    open_total = _num(((op.get("total") or {}).get("american"))) if isinstance(op.get("total"), dict) else None
    ml_home, ml_away = _ml(hto), _ml(o.get("awayTeamOdds"))
    if isinstance(o.get("moneyline"), dict):                  # scoreboard layout: moneyline.home.close.odds
        sb_ml = lambda s: _ml({"moneyLine": ((o["moneyline"].get(s) or {}).get("close") or {}).get("odds")})
        ml_home, ml_away = ml_home if ml_home is not None else sb_ml("home"), ml_away if ml_away is not None else sb_ml("away")
    if open_spread is None and isinstance(o.get("pointSpread"), dict):
        open_spread = _num(re.sub(r"[^\d.+-]", "", str(((o["pointSpread"].get("home") or {}).get("open") or {}).get("line") or "")))
    if open_total is None and isinstance(o.get("total"), dict):
        open_total = _num(re.sub(r"[^\d.]", "", str(((o["total"].get("over") or {}).get("open") or {}).get("line") or "")))
    return {"game_id": game_id, "provider": (o.get("provider") or {}).get("name") or "unknown", "spread_home": spread,
            "total": total, "ml_home": ml_home, "ml_away": ml_away,
            "open_spread_home": open_spread, "open_total": open_total, "source": source}


def lines_from_summary(game_id: str, summ: dict) -> list[dict]:
    return [ln for p in summ.get("pickcenter") or []
            if "live" not in ((p.get("provider") or {}).get("name") or "").lower()
            for ln in [_line(game_id, p, "summary")] if ln]


def lines_from_core(game_id: str, items: list[dict]) -> list[dict]:
    return [ln for p in items if "live" not in ((p.get("provider") or {}).get("name") or "").lower()
            for ln in [_line(game_id, p, "core")] if ln]


def _ma(s: str) -> tuple[int | None, int | None]:
    try:
        a, b = str(s).split("-")
        return int(a), int(b)
    except ValueError:
        return None, None


def team_box(game_id: str, summ: dict) -> list[dict]:
    """Two rows (one per team) from a summary's boxscore."""
    teams = (summ.get("boxscore") or {}).get("teams") or []
    comp = ((summ.get("header") or {}).get("competitions") or [{}])[0]
    score = {c["id"]: c.get("score") for c in comp.get("competitors") or []}
    if len(teams) != 2:
        return []
    out = []
    for t, o in ((teams[0], teams[1]), (teams[1], teams[0])):
        s = {x["name"]: x.get("displayValue") for x in t.get("statistics") or []}
        fgm, fga = _ma(s.get("fieldGoalsMade-fieldGoalsAttempted", ""))
        tpm, tpa = _ma(s.get("threePointFieldGoalsMade-threePointFieldGoalsAttempted", ""))
        ftm, fta = _ma(s.get("freeThrowsMade-freeThrowsAttempted", ""))
        g = lambda k: int(s[k]) if s.get(k) not in (None, "", "--") else None
        out.append({"game_id": game_id, "team_id": t["team"]["id"], "opp_id": o["team"]["id"], "home_away": t.get("homeAway"),
                    "pts": int(score[t["team"]["id"]]) if score.get(t["team"]["id"]) else None,
                    "fgm": fgm, "fga": fga, "fg3m": tpm, "fg3a": tpa, "ftm": ftm, "fta": fta,
                    "oreb": g("offensiveRebounds"), "dreb": g("defensiveRebounds"), "ast": g("assists"),
                    "stl": g("steals"), "blk": g("blocks"), "tov": g("totalTurnovers") if s.get("totalTurnovers") else g("turnovers"),
                    "pf": g("fouls"), "source": "espn"})
    return out
