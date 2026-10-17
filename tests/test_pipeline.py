"""Daily pipeline pieces that run offline: scheduling, injury matching, local store, grading, report search."""
import datetime as dt

import numpy as np
import pandas as pd

from nbaprops.pipeline import inputs, overnight
from nbaprops.pipeline.inputs import ET
from nbaprops.pipeline.store import LocalStore, _apply
from nbaprops.sources import injury_report as ir
from scripts import daily


def test_auto_mode_windows_handle_both_utc_offsets():
    at = lambda h, m: dt.datetime(2026, 11, 3, h, m, tzinfo=ET)
    assert daily.auto_mode(at(5, 15)) == "overnight"
    assert daily.auto_mode(at(10, 0)) == "morning" and daily.auto_mode(at(9, 0)) is None
    assert daily.auto_mode(at(17, 30)) == "pretip" and daily.auto_mode(at(16, 30)) is None
    assert daily.auto_mode(at(14, 0)) is None


def test_replay_asof():
    d = dt.date(2025, 10, 21)
    assert daily.replay_asof("pretip", d) == dt.datetime(2025, 10, 21, 21, 30, tzinfo=dt.timezone.utc)
    assert daily.replay_asof("overnight", d).astimezone(ET).date() == dt.date(2025, 10, 22)


def _roster():
    rows = [("LAL", "1", "Bronny James"), ("OKC", "2", "Jaylin Williams"), ("GSW", "3", "Jimmy Butler III"),
            ("BKN", "4", "Nic Claxton"), ("BOS", "5", "Sam Hauser"), ("BOS", "6", "Jaylen Brown")]
    r = pd.DataFrame(rows, columns=["team", "espn_player_id", "player_name"])
    r["espn_injury_status"] = [None, None, None, None, "Day-To-Day", "Out"]
    r["espn_injury_date"] = [pd.NaT] * 4 + [pd.Timestamp("2026-10-16T23:00Z"), pd.Timestamp("2026-10-21T23:00Z")]
    return r


def _rep(team, player, status):
    return ir.InjuryRow("2025-10-21T09:30:00", "2025-10-21", "07:30", "HOU@OKC", team, player, status, "x")


def test_injury_matching_never_crosses_players():
    report = ([_rep("Los Angeles Lakers", "James, LeBron", "Out"),
               _rep("Oklahoma City Thunder", "Williams, Jalen", "Out"),
               _rep("Golden State Warriors", "Butler III, Jimmy", "Probable"),
               _rep("Brooklyn Nets", "Claxton, Nicolas", "Questionable")], "url")
    r, rep = inputs.injury_status(_roster(), dt.date(2025, 10, 21), dt.datetime(2025, 10, 21, 14, tzinfo=dt.timezone.utc),
                                  live=False, report=report)
    s = r.set_index("player_name")
    assert s.loc["Bronny James", "p_play"] == 1.0 and s.loc["Jaylin Williams", "p_play"] == 1.0
    assert s.loc["Jimmy Butler III", "injury_status"] == "Probable" and s.loc["Jimmy Butler III", "p_play"] == 0.93
    assert s.loc["Nic Claxton", "p_play"] == 0.55
    assert rep.set_index("player_name")["espn_player_id"].isna().loc[["James, LeBron", "Williams, Jalen"]].all()
    assert s.loc["Sam Hauser", "injury_source"] == "none"          # replays never use ESPN roster flags


def test_espn_flags_fill_teams_without_official_rows_point_in_time():
    r, _ = inputs.injury_status(_roster(), dt.date(2026, 10, 20), dt.datetime(2026, 10, 20, 14, tzinfo=dt.timezone.utc),
                                live=True, report=([], None))
    s = r.set_index("player_name")
    assert s.loc["Sam Hauser", "injury_status"] == "Questionable" and s.loc["Sam Hauser", "injury_source"] == "espn_roster"
    assert s.loc["Jaylen Brown", "p_play"] == 1.0                  # flag dated after asof is ignored


def test_latest_report_takes_last_slot_at_or_before_asof(monkeypatch):
    seen = []
    good = ir.report_url(dt.datetime(2025, 10, 21, 9))
    monkeypatch.setattr(ir, "fetch_pdf", lambda url: seen.append(url) or (b"%PDF" if url == good else None))
    monkeypatch.setattr(ir, "parse_pdf", lambda b: [_rep("Boston Celtics", "Hauser, Sam", "Out")])
    rows, url = inputs.latest_report(dt.datetime(2025, 10, 21, 11, 20), dt.datetime(2025, 10, 20, 6))
    assert url == good and seen[0] == ir.report_url(dt.datetime(2025, 10, 21, 11)) and len(rows) == 1


class FakeRemote:
    def read(self, table, columns="*", filters=None):
        return _apply(pd.DataFrame({"game_id": ["a", "b"], "x": [1, 2]}), filters)


def test_local_store_merges_fallback_and_never_reads_pipeline_tables_remotely(tmp_path):
    s = LocalStore(tmp_path, FakeRemote())
    s.upsert("games", pd.DataFrame({"game_id": ["b", "c"], "x": [20, 3]}))
    g = s.read("games").set_index("game_id")["x"]
    assert g.to_dict() == {"a": 1, "b": 20, "c": 3}
    assert s.read("games", filters={"game_id": "in.(a,c)"})["game_id"].tolist() == ["a", "c"]
    assert s.read("projections").empty
    s.upsert("pipeline_runs", pd.DataFrame([{"run_id": "r1", "summary": {"games": 2}}]))
    assert s.read("pipeline_runs")["summary"].iloc[0] == '{"games": 2}'


def test_grade_excludes_dq_and_dnp():
    proj = pd.DataFrame({"run_id": "r", "game_id": "g", "player_key": ["1", "2", "3", "4"], "run_kind": "live",
                         "mode": "pretip", "game_date": "2025-10-21", "p_play": 1.0, "confidence": "normal",
                         **{f"proj_{s}": 10.0 for s in overnight.GRADE_STATS}})
    pg = pd.DataFrame({"game_id": "g", "espn_player_id": ["e1", "e2", "e3", "e9"], "nba_player_id": [1, 2, 3, 9],
                       "did_not_play": [False, False, True, False], "dq_flag": [False, True, False, False],
                       "min": [30, 20, np.nan, 5], "fg2m": 3, "fg3m": 1, "ftm": 2, "pts": [11, 11, np.nan, 11],
                       "oreb": 1, "dreb": 4, "ast": 2, "stl": 1, "blk": 0, "tov": 1})
    g = overnight.grade(proj, pg, dt.datetime(2025, 10, 22, tzinfo=dt.timezone.utc)).set_index("player_key")
    assert g.loc["1", "err_pts"] == -1 and g.loc["1", "err_reb"] == 5 and g.loc["1", "played"]
    assert g.loc["2", "dq_excluded"] and np.isnan(g.loc["2", "err_pts"])
    assert not g.loc["3", "played"] and not g.loc["4", "played"] and np.isnan(g.loc["4", "err_min"])
