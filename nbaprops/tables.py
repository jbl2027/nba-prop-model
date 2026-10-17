"""Canonical table builders shared by the backfill and the daily pipeline.

Keys: games by ESPN game id (`game_id`, the daily source; nba_game_id kept as a column, null for
ESPN-only games such as the NBA Cup final). Player rows by (game_id, espn_player_id), nba_player_id
from the crosswalk. Everything here uses box-score components only (parity rule 7).
"""
from __future__ import annotations

import datetime as dt
import math
import re
from zoneinfo import ZoneInfo

import pandas as pd

from nbaprops.reference.arenas import HIGH_ALTITUDE_M, TEAM_HOME_VENUE, VENUES
from nbaprops.reference.teams import ESPN_ABBR_TO_TRICODE, ESPN_ID_TO_TRICODE
from nbaprops.sources import espn

ET = ZoneInfo("America/New_York")


# ---------------------------------------------------------------- games
def game_record(summ: dict | None, sched: dict, nba_game_id: str | None, season: str) -> dict:
    """sched = espn.game_row(...) for the event (works even when the summary is missing)."""
    venue_id, neutral, n_ot = None, None, None
    if summ:
        comp = summ["header"]["competitions"][0]
        venue_id = ((summ.get("gameInfo") or {}).get("venue") or {}).get("id")
        neutral = bool(comp.get("neutralSite"))
        n_ot = max(len(c.get("linescores") or []) for c in comp["competitors"]) - 4
    if venue_id not in VENUES:
        venue_id = TEAM_HOME_VENUE.get(sched["home"])
    return {"game_id": sched["espn_game_id"], "nba_game_id": nba_game_id, "season": season,
            "season_type": sched["season_type"], "game_date": espn.tip_date_et(sched["tip_utc"]).isoformat(),
            "tip_utc": pd.Timestamp(sched["tip_utc"]).tz_convert("UTC"), "home": sched["home"], "away": sched["away"],
            "home_score": sched["home_score"], "away_score": sched["away_score"],
            "n_ot": n_ot if n_ot is None or n_ot >= 0 else 0, "venue_id": venue_id, "neutral_site": neutral,
            # ESPN-only regular-season game = NBA Cup final: real game, but not in official season stats
            "nba_cup_final": nba_game_id is None and sched["season_type"] == "regular"}


# ---------------------------------------------------------------- team totals
def _ma(s: str) -> tuple[int, int]:
    m, a = s.split("-")
    return int(m), int(a)


def team_totals_espn(summ: dict) -> dict[str, dict]:
    out = {}
    for t in summ["boxscore"].get("teams", []):
        v = {s["name"]: s.get("displayValue") for s in t["statistics"]}
        fgm, fga = _ma(v["fieldGoalsMade-fieldGoalsAttempted"])
        fg3m, fg3a = _ma(v["threePointFieldGoalsMade-threePointFieldGoalsAttempted"])
        ftm, fta = _ma(v["freeThrowsMade-freeThrowsAttempted"])
        out[ESPN_ID_TO_TRICODE[t["team"]["id"]]] = {
            "fg2m": fgm - fg3m, "fg2a": fga - fg3a, "fg3m": fg3m, "fg3a": fg3a, "ftm": ftm, "fta": fta,
            "oreb": int(v["offensiveRebounds"]), "dreb": int(v["defensiveRebounds"]), "ast": int(v["assists"]),
            "stl": int(v["steals"]), "blk": int(v["blocks"]),
            "tov": int(v.get("totalTurnovers") or v["turnovers"]), "pf": int(v["fouls"])}
    return out


def team_totals_cdn(game: dict) -> dict[str, dict]:
    out = {}
    for t in (game["homeTeam"], game["awayTeam"]):
        s = t["statistics"]
        out[t["teamTricode"]] = {
            "fg2m": s["twoPointersMade"], "fg2a": s["twoPointersAttempted"], "fg3m": s["threePointersMade"],
            "fg3a": s["threePointersAttempted"], "ftm": s["freeThrowsMade"], "fta": s["freeThrowsAttempted"],
            "oreb": s["reboundsOffensive"], "dreb": s["reboundsDefensive"], "ast": s["assists"], "stl": s["steals"],
            "blk": s["blocks"], "tov": s.get("turnoversTotal", s["turnovers"]), "pf": s["foulsPersonal"]}
    return out


def possessions(t: dict) -> float:
    """Box-score possession estimate: FGA + 0.44*FTA - OREB + TOV."""
    return t["fg2a"] + t["fg3a"] + 0.44 * t["fta"] - t["oreb"] + t["tov"]


def team_game_rows(game: dict, totals: dict[str, dict], source: str) -> list[dict]:
    rows = []
    if len(totals) != 2:
        return rows
    minutes = 48 + 5 * (game["n_ot"] or 0)
    game_poss = sum(possessions(t) for t in totals.values()) / 2
    for team, t in totals.items():
        opp = game["away"] if team == game["home"] else game["home"]
        pts = game["home_score"] if team == game["home"] else game["away_score"]
        rows.append({"game_id": game["game_id"], "team": team, "opp": opp, "is_home": team == game["home"],
                     **t, "pts": pts, "opp_pts": game["away_score"] if team == game["home"] else game["home_score"],
                     "poss": round(possessions(t), 2), "game_poss": round(game_poss, 2),
                     "pace": round(game_poss * 48 / minutes, 2), "source": source})
    return rows


def assemble_game(res: dict, sched: dict, nba_game_id: str | None, season: str) -> dict:
    """games / player_games / team_games rows for one game from quality.resolve_game output.

    Shared by the backfill and the daily ingest so both build identical rows.
    """
    summ = res["summary"]
    g = game_record(summ, sched, nba_game_id, season)
    if res["cdn"] is not None and g["n_ot"] is None:
        g["n_ot"] = max(0, int(res["cdn"].get("period", 4)) - 4)
    pgs = []
    for r in res["rows"]:
        r = {k: v for k, v in r.items() if k != "jersey"}
        if not r.get("espn_player_id"):
            if r["did_not_play"] or r.get("nba_player_id") is None:
                continue  # id-less DNP placeholder; a real miss is caught by the gate
            r["espn_player_id"] = f"nba:{r['nba_player_id']}"
        pgs.append({"game_id": g["game_id"], **r})
    totals = {}
    if summ:
        totals.update({t: v for t, v in team_totals_espn(summ).items() if res["team_source"].get(t) == "espn"})
    if res["cdn"] is not None:
        totals.update({t: v for t, v in team_totals_cdn(res["cdn"]).items() if res["team_source"].get(t) == "cdn"})
    tgs = [{**r, "source": res["team_source"].get(r["team"], r["source"])} for r in team_game_rows(g, totals, "espn")]
    return {"game": g, "player_games": pgs, "team_games": tgs}


# ---------------------------------------------------------------- spreads / totals
def line_record(game: dict, line: dict | None, fetched_at_utc: str | None) -> dict | None:
    """spread_home < 0 means the home team is favored. Parsed from `details` ("LAL -7.5" / "EVEN")."""
    if not line:
        return None
    det = (line.get("details") or "").strip()
    m = re.match(r"([A-Za-z]+)\s+([-+]?\d+(?:\.\d+)?)$", det)
    if det.upper() in ("EVEN", "PK", "PICK"):
        spread_home = 0.0
    elif m:
        fav = ESPN_ABBR_TO_TRICODE.get(m.group(1).upper(), m.group(1).upper())
        val = float(m.group(2))
        spread_home = val if fav == game["home"] else -val
    else:
        return None
    return {"game_id": game["game_id"], "source": line["source"], "provider": line["provider"],
            "spread_home": spread_home, "total": float(line["total"]), "details": det,
            "fetched_at_utc": fetched_at_utc,
            # Historical ESPN lines are untimestamped (probably closing): known leak, see CLAUDE.md.
            "is_historical_closing": True}


# ---------------------------------------------------------------- schedule context
def _haversine_km(a: tuple[float, float], b: tuple[float, float]) -> float:
    la1, lo1, la2, lo2 = map(math.radians, (*a, *b))
    h = math.sin((la2 - la1) / 2) ** 2 + math.cos(la1) * math.cos(la2) * math.sin((lo2 - lo1) / 2) ** 2
    return 6371.0 * 2 * math.asin(math.sqrt(h))


def _utc_offset_h(tz: str, when: dt.datetime) -> float:
    return ZoneInfo(tz).utcoffset(when).total_seconds() / 3600


def team_context(games: pd.DataFrame) -> pd.DataFrame:
    """Per (game_id, team): rest, B2B, home/away sequence, travel, time-zone shift, altitude, density.

    Uses only the schedule (known in advance), so it is point-in-time safe. Computed within a season.
    """
    long = pd.concat([
        games.assign(team=games["home"], opp=games["away"], loc="H"),
        games.assign(team=games["away"], opp=games["home"], loc="A"),
    ])
    long.loc[long["neutral_site"].fillna(False).astype(bool), "loc"] = "A"  # neutral: both teams travel
    long = long.sort_values(["season", "team", "tip_utc"])
    rows = []
    for (_, team), g in long.groupby(["season", "team"]):
        prev = None
        dates = pd.to_datetime(g["game_date"]).tolist()
        for i, r in enumerate(g.itertuples(index=False)):
            v = VENUES[r.venue_id]
            d = dates[i]
            rec = {"game_id": r.game_id, "team": team, "opp": r.opp, "loc": r.loc,
                   "altitude_m": v[4], "high_altitude_visit": v[4] >= HIGH_ALTITUDE_M and r.loc == "A",
                   "games_last_7d": sum(1 for x in dates[:i] if 1 <= (d - x).days <= 7)}
            if prev is None:
                rec.update(days_rest=None, b2b=False, b2b_seq=None, travel_km=None, tz_shift_h=None)
            else:
                pv = VENUES[prev.venue_id]
                rest = (d - dates[i - 1]).days - 1
                tip, ptip = r.tip_utc.to_pydatetime(), prev.tip_utc.to_pydatetime()
                rec.update(days_rest=rest, b2b=rest == 0, b2b_seq=(prev.loc + r.loc) if rest == 0 else None,
                           travel_km=round(_haversine_km(pv[1:3], v[1:3]), 1),
                           tz_shift_h=_utc_offset_h(v[3], tip) - _utc_offset_h(pv[3], ptip))
            rows.append(rec)
            prev = r
    ctx = pd.DataFrame(rows)
    opp_rest = ctx.set_index(["game_id", "team"])["days_rest"]
    ctx["opp_days_rest"] = [opp_rest.get((g, o)) for g, o in zip(ctx["game_id"], ctx["opp"])]
    ctx["rest_diff"] = ctx["days_rest"] - ctx["opp_days_rest"]
    return ctx


# ---------------------------------------------------------------- players (bio)
def player_bio(ath: dict) -> dict:
    """ESPN core athlete record -> bio row (available to the daily cloud pipeline for new players)."""
    draft = ath.get("draft") or {}
    pos = ath.get("position")
    return {"espn_player_id": str(ath["id"]), "player_name": ath.get("displayName"),
            "birthdate": (ath.get("dateOfBirth") or "")[:10] or None,
            "height_in": int(ath["height"]) if ath.get("height") else None,
            "weight_lb": int(ath["weight"]) if ath.get("weight") else None,
            "position": pos.get("abbreviation") if isinstance(pos, dict) else pos,
            "draft_year": draft.get("year"), "draft_round": draft.get("round"),
            "draft_number": draft.get("selection"),
            "country": (ath.get("birthPlace") or {}).get("country")}
