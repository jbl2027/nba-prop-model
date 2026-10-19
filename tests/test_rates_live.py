"""Milestone 7 shadow rows, today's venue for scheduled games, replay rosters with report-only players."""
import datetime as dt

import pandas as pd

from nbaprops.pipeline import inputs
from nbaprops.pipeline.rates_live import COMP, SUFFIX, shadow_rows
from nbaprops.reference.arenas import TEAM_HOME_VENUE
from nbaprops.sources.injury_report import InjuryRow


def test_shadow_rows_use_champion_minutes_and_separate_run():
    out = pd.DataFrame({"run_id": ["r1"], "run_kind": ["live"], "mode": ["pretip"], "model_version": ["structural-v1"],
                        "game_id": ["g"], "player_key": ["p"], "proj_min": [30.0], "proj_pts": [99.0], "p_play": [0.9]})
    m7 = pd.DataFrame({"game_id": ["g"], "player_key": ["p"], **{f"m7_r_{c}": [0.1] for c in COMP}})
    s = shadow_rows(out, m7, "v7")
    assert list(s.columns) == list(out.columns)
    r = s.iloc[0]
    assert r["run_id"] == "r1" + SUFFIX and r["run_kind"] == "shadow" and r["model_version"] == "structural-v1+m7-rates-v7"
    assert r["proj_min"] == 30 and r["p_play"] == 0.9
    assert abs(r["proj_pts"] - 30 * 0.1 * (2 + 3 + 1)) < 1e-9          # 2 FG2M + 3 FG3M + FTM
    assert shadow_rows(out.assign(run_kind="replay"), m7, "v7")["run_kind"].iloc[0] == "replay_shadow"


def test_venue_from_scoreboard_with_home_fallback():
    ev = {"competitions": [{"venue": {"id": "999999"}, "neutralSite": False}]}
    assert inputs.venue(ev, "BOS") == (TEAM_HOME_VENUE["BOS"], False)
    known = TEAM_HOME_VENUE["DEN"]
    assert inputs.venue({"competitions": [{"venue": {"id": known}, "neutralSite": True}]}, "BOS") == (known, True)


def test_replay_roster_adds_report_only_players():
    roster = pd.DataFrame({"team": ["BOS"], "espn_player_id": ["1"], "player_name": ["Jayson Tatum"]})
    hist_games = pd.DataFrame({"game_id": ["a", "b"], "season": ["2025-26"] * 2,
                               "tip_utc": pd.to_datetime(["2025-11-01", "2025-11-03"], utc=True)})
    hist_pg = pd.DataFrame({"game_id": ["a", "b", "b"], "espn_player_id": ["1", "2", "3"],
                            "player_name": ["Jayson Tatum", "Jaylen Brown", "Al Horford"], "team": ["BOS", "BOS", "GSW"]})
    rows = [InjuryRow(report_ts="2025-11-05T17:30:00", game_date="2025-11-05", game_time_et=None, matchup="X@BOS",
                      team="Boston Celtics", player=p, status=s, reason="")
            for p, s in (("Brown, Jaylen", "Out"), ("Horford, Al", "Out"), ("Tatum, Jayson", "Probable"),
                         ("Nobody, Some", "Out"))]
    r = inputs.add_report_players(roster, (rows, "u"), dt.date(2025, 11, 5), hist_pg, hist_games, "2025-26")
    assert sorted(r["espn_player_id"]) == ["1", "2", "3"]               # Brown (same team), Horford (traded); no dup
    assert set(r.loc[r["espn_player_id"] != "1", "source"]) == {"replay_report"}
