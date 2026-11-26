import pandas as pd

from nbaprops.ncaab import espn, ingest

TEAMS = pd.DataFrame([
    {"espn_team_id": "249", "display_name": "North Texas Mean Green", "location": "North Texas", "name": "Mean Green"},
    {"espn_team_id": "2377", "display_name": "McNeese Cowboys", "location": "McNeese", "name": "Cowboys"},
    {"espn_team_id": "2599", "display_name": "St. John's Red Storm", "location": "St. John's", "name": "Red Storm"},
    {"espn_team_id": "85", "display_name": "IU Indianapolis Jaguars", "location": "IU Indianapolis", "name": "Jaguars"},
    {"espn_team_id": "41", "display_name": "UConn Huskies", "location": "UConn", "name": "Huskies"},
])
GAMES = pd.DataFrame([
    {"game_id": "g1", "tip_utc": "2026-11-05T22:00Z", "home_id": "249", "away_id": "2377"},
    {"game_id": "g2", "tip_utc": "2026-11-06T00:00Z", "home_id": "41", "away_id": "2599"},     # PropLine flips home/away
    {"game_id": "g3", "tip_utc": "2026-11-06T01:00Z", "home_id": "85", "away_id": "999"},      # unknown team via game
])


def test_crosswalk_names_aliases_and_game_match():
    ev = pd.DataFrame([
        {"propline_event_id": "1", "home_team": "North Texas", "away_team": "McNeese", "commence_utc": "2026-11-05T22:00:00Z"},
        {"propline_event_id": "2", "home_team": "St. John's", "away_team": "UConn", "commence_utc": "2026-11-06T00:05:00Z"},
        {"propline_event_id": "3", "home_team": "IU Indy", "away_team": "Brand New U", "commence_utc": "2026-11-06T01:00:00Z"},
        {"propline_event_id": "4", "home_team": "Albany vs Manhattan", "away_team": "University", "commence_utc": "2026-11-06T00:00:00Z"},
    ])
    xw = ingest.map_teams(ev, TEAMS, GAMES, {})
    assert xw["North Texas"] == ("249", "normalized") and xw["St. John's"][0] == "2599" and xw["IU Indy"][0] == "85"
    assert xw["Brand New U"] == ("999", "game_match")            # its opponent is known and there is one game
    assert xw["University"] == (None, None)                      # junk stays unmapped (logged, not dropped)
    em = ingest.map_events(ev, xw, GAMES)
    assert em == {"1": "g1", "2": "g2", "3": "g3"}
    # an already-known crosswalk entry wins
    assert ingest.map_teams(ev, TEAMS, GAMES, {"North Texas": "x"})["North Texas"] == ("x", "known")
    # a stored unmapped name (null -> NaN from the database) is retried, not treated as known
    assert ingest.map_teams(ev, TEAMS, GAMES, {"North Texas": float("nan")})["North Texas"] == ("249", "normalized")


def test_line_parsing_scoreboard_and_core_layouts():
    sb = {"provider": {"name": "DraftKings"}, "spread": 2.5, "overUnder": 140.5,
          "moneyline": {"home": {"close": {"odds": "+120"}, "open": {"odds": "+110"}},
                        "away": {"close": {"odds": "-142"}}},
          "pointSpread": {"home": {"open": {"line": "+1.5"}}}, "total": {"over": {"open": {"line": "o143.5"}}}}
    ln = espn._line("g", sb, "scoreboard")
    assert (ln["spread_home"], ln["total"], ln["ml_home"], ln["ml_away"]) == (2.5, 140.5, 120, -142)
    assert (ln["open_spread_home"], ln["open_total"]) == (1.5, 143.5)
    core = {"provider": {"name": "ESPN BET"}, "spread": -16.5, "overUnder": 152.5,
            "open": {"total": {"american": "148.5"}},
            "homeTeamOdds": {"moneyLine": -1400, "open": {"pointSpread": {"american": "-17.5"}}},
            "awayTeamOdds": {"moneyLine": 750}}
    ln = espn.lines_from_core("g", [core, {**core, "provider": {"name": "ESPN Bet - Live Odds"}}])
    assert len(ln) == 1 and (ln[0]["open_spread_home"], ln[0]["open_total"], ln[0]["ml_home"]) == (-17.5, 148.5, -1400)
    assert espn.lines_from_summary("g", {"pickcenter": [{"provider": {"name": "x"}}]}) == []    # no numbers -> nothing


def test_team_box_parse():
    st = lambda **k: [{"name": n, "displayValue": v} for n, v in k.items()]
    summ = {"boxscore": {"teams": [
        {"team": {"id": "41"}, "homeAway": "away",
         "statistics": st(**{"fieldGoalsMade-fieldGoalsAttempted": "21-68",
                             "threePointFieldGoalsMade-threePointFieldGoalsAttempted": "9-33",
                             "freeThrowsMade-freeThrowsAttempted": "12-16", "offensiveRebounds": "22",
                             "defensiveRebounds": "24", "assists": "9", "steals": "4", "blocks": "2",
                             "totalTurnovers": "11", "fouls": "22"})},
        {"team": {"id": "130"}, "homeAway": "home", "statistics": st(**{"fieldGoalsMade-fieldGoalsAttempted": "21-55"})}]},
        "header": {"competitions": [{"competitors": [{"id": "41", "score": "63"}, {"id": "130", "score": "69"}]}]}}
    a, h = espn.team_box("g", summ)
    assert (a["team_id"], a["opp_id"], a["pts"], a["fga"], a["fg3m"], a["fta"], a["oreb"], a["tov"]) == \
        ("41", "130", 63, 68, 9, 16, 22, 11)
    assert h["pts"] == 69 and h["oreb"] is None


def test_season_of():
    import datetime as dt
    assert espn.season_of(dt.date(2026, 11, 5)) == 2027 and espn.season_of(dt.date(2027, 3, 20)) == 2027


def test_content_matchup_brief():
    from nbaprops.content import ncaab as c
    fac = lambda p: {k: [0.5, p] for k in ("efg", "tov", "orb", "ftr", "tpar", "tp")}
    team = lambda i, ab, po, pd: {"id": i, "school": ab.title(), "abbr": ab, "rating": {"net_rank": 3, "n_teams": 365},
                                 "factors": {"off": fac(po), "def": fac(pd), "ppg": 80, "opp_ppg": 70, "games": 6},
                                 "record": {"w": 5, "l": 1, "ats_w": 4, "ats_l": 2, "ats_p": 0, "splits": {"home": {"w": 3, "l": 0, "margin": 12.5}}},
                                 "recent": [{"date": "2026-11-20", "site": "away", "pts": 70, "opp_pts": 60, "opp_abbr": "X", "opp_rank": 40, "spread": -3.5, "ats": "W"}],
                                 "trend": [], "rest_days": 2, "miles": 0}
    d = {"call": {"proj_home": 80, "proj_away": 70, "home_win_p": 0.8}, "home": team("1", "HOU", 90, 90), "away": team("2", "RICE", 20, 10),
         "h2h": [], "game": {}}
    b = c.brief(d)
    assert b["projected_score"] == "RICE 70 - HOU 80" and b["home"]["splits"]["home"] == "3-0 (avg margin +12.5)"
    assert b["away"]["last5"] == ["11-20 @ #40 X: W 70-60, -3.5 covered"]
    assert len(b["style_callouts"]) == 3 and all(s.startswith("Edge Hou") for s in b["style_callouts"])   # no 3P% callout
    assert c.brief(None) is None
