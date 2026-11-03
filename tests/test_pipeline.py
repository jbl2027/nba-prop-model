"""Daily pipeline pieces that run offline: scheduling, injury matching, local store, grading, report search."""
import datetime as dt

import numpy as np
import pandas as pd

from nbaprops.pipeline import inputs, overnight
from nbaprops.pipeline.inputs import ET
from nbaprops.pipeline.store import LocalStore, _apply
from nbaprops.sources import injury_report as ir
from scripts import daily


def test_due_modes_survive_late_cron_and_skip_done():
    at = lambda h, m: dt.datetime(2026, 11, 3, h, m, tzinfo=ET)
    nothing = lambda d, m: False
    assert daily.due_modes(at(2, 0), nothing) == []
    # early right after overnight, in the same run; never before overnight has succeeded
    assert daily.due_modes(at(5, 15), nothing) == [("overnight", dt.date(2026, 11, 2)), ("early", dt.date(2026, 11, 3))]
    assert daily.due_modes(at(6, 15), lambda d, m: m == "overnight") == [("early", dt.date(2026, 11, 3))]
    assert daily.due_modes(at(6, 15), lambda d, m: m in ("overnight", "early")) == []
    # cron 3 h late: overnight still runs, then morning, in that order
    assert daily.due_modes(at(13, 1), nothing) == [("overnight", dt.date(2026, 11, 2)), ("morning", dt.date(2026, 11, 3))]
    done = lambda d, m: m in ("overnight", "morning")
    assert daily.due_modes(at(14, 0), done) == []
    assert daily.due_modes(at(19, 18), done) == [("pretip", dt.date(2026, 11, 3))]
    # morning never ran: once pretip is due, only pretip
    assert daily.due_modes(at(17, 30), lambda d, m: m == "overnight") == [("pretip", dt.date(2026, 11, 3))]


def test_replay_asof():
    d = dt.date(2025, 10, 21)
    assert daily.replay_asof("pretip", d) == dt.datetime(2025, 10, 21, 21, 30, tzinfo=dt.timezone.utc)
    assert daily.replay_asof("overnight", d).astimezone(ET).date() == dt.date(2025, 10, 22)
    assert daily.replay_asof("early", d) == dt.datetime(2025, 10, 21, 10, 0, tzinfo=dt.timezone.utc)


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


def test_finalize_uses_appearance_share_only_for_unlisted():
    from nbaprops.pipeline import projector
    proj = pd.DataFrame({"game_id": "g", "team": ["AAA", "AAA", "AAA"], "espn_player_id": ["1", "2", "3"],
                         "app_share": [0.6, 0.7, 0.8], "game_date": pd.to_datetime("2026-10-20"),
                         "tip_utc": pd.Timestamp("2026-10-20T23:30Z")})
    for c in ["player_key", "nba_player_id", "player_name", "pos_group", "confidence", "confidence_reason",
              "team_changer", "n_hist", "n_season", "games_since_return"] + [f"proj_{c}" for c in projector.PROJ_OUT]:
        proj[c] = 1
    roster = pd.DataFrame({"team": "AAA", "espn_player_id": ["1", "2", "3"],
                           "injury_status": [None, "Questionable", "Available"],
                           "injury_source": ["none", "official_report", "official_report"],
                           "injury_report_ts": None, "p_play": [1.0, 0.55, 1.0]})
    run = {"run_id": "r", "run_kind": "test", "mode": "morning", "model_version": "v", "asof_utc": "x"}
    out = projector.finalize(proj, roster, [{"espn_game_id": "g", "home": "AAA", "away": "BBB"}], pd.DataFrame(), run)
    assert out["p_play"].tolist() == [0.6, 0.55, 1.0]


def test_season_avg_baseline_this_season_and_last_season_fallback():
    dates = ["2025-03-01", "2025-03-03", "2025-10-21", "2025-10-23"]
    games = pd.DataFrame({"game_id": ["a", "b", "c", "d"], "season": ["2024-25", "2024-25", "2025-26", "2025-26"],
                          "season_type": "regular", "game_date": dates,
                          "tip_utc": pd.to_datetime([f"{d}T23:30Z" for d in dates])})
    pg = pd.DataFrame({"game_id": ["a", "b", "c", "d"], "espn_player_id": "e1", "nba_player_id": pd.array([7] * 4, "Int64"),
                       "did_not_play": False, "dq_flag": False, "min": [30, 20, 34, 36], "pts": [20, 10, 30, 0],
                       "fg2m": 0, "fg3m": 0, "ftm": 0, "oreb": 1, "dreb": 3, "ast": [2, 4, 6, 8], "stl": 0, "blk": 0, "tov": 1})
    b = overnight.season_avg_baseline(games, pg, ["c", "d"], dt.datetime(2025, 10, 24, tzinfo=dt.timezone.utc))
    b = b.set_index("game_id")
    assert b.loc["c", "source"] == "last_season" and b.loc["c", "b_pts"] == 15 and b.loc["c", "n_games"] == 2
    assert b.loc["d", "source"] == "this_season" and b.loc["d", "b_pts"] == 30 and b.loc["d", "b_ast"] == 6
    assert b.loc["d", "b_pra"] == 30 + 4 + 6


def test_history_cache_rereads_recent_games_and_falls_back_on_mismatch(tmp_path, monkeypatch):
    from nbaprops import db
    from nbaprops.pipeline import projector as pj

    games = pd.DataFrame({"game_id": ["g1", "g2", "g3"], "game_date": ["2026-09-01", "2026-10-20", "2026-10-21"]})
    server = pd.DataFrame({"game_id": ["g1", "g1", "g2", "g3"], "espn_player_id": ["1", "2", "1", "1"],
                           "pts": [10, 12, 20, 30], "dq_flag": [False, False, False, True]})
    reads = []

    class Remote:
        name = "supabase"

        def read(self, table, columns="*", filters=None):
            reads.append(filters)
            return _apply(server, filters) if filters else server.copy()

    monkeypatch.setattr(pj, "HISTORY_CACHE", str(tmp_path))
    monkeypatch.setattr(db, "count", lambda t, _raw=None: int(server["dq_flag"].sum()) if _raw else len(server))
    full = pj.read_player_games(Remote(), games)
    assert reads == [None] and len(full) == 4                                  # no cache yet: one full read
    server.loc[2, "pts"] = 21                                                  # a recent game changed
    again = pj.read_player_games(Remote(), games)
    assert reads[1] == {"game_id": "in.(g2,g3)"} and again.loc[again["game_id"] == "g2", "pts"].item() == 21
    server.loc[0, "dq_flag"] = True                                            # an old game changed (DQ) -> full read
    pj.read_player_games(Remote(), games)
    assert reads[2:] == [{"game_id": "in.(g2,g3)"}, None]


def test_history_cache_missing_a_column_forces_full_read(tmp_path, monkeypatch):
    """A cache written before a column was added (starter, for M6) must not be reused: blanks would leak into features."""
    from nbaprops import db
    from nbaprops.pipeline import projector as pj
    monkeypatch.setattr(pj, "HISTORY_CACHE", str(tmp_path))
    monkeypatch.setattr(db, "count", lambda *a, **k: 1)
    cols = pj.PG_COLS.split(",")
    pd.DataFrame([{c: 1 for c in cols if c != "starter"} | {"game_id": "g0", "espn_player_id": "x", "dq_flag": False}]) \
        .to_parquet(tmp_path / "player_games.parquet")
    calls = []

    class S:
        name = "supabase"

        def read(self, table, columns, filters=None):
            calls.append(filters)
            return pd.DataFrame([{c: 0 for c in cols} | {"game_id": "g1", "espn_player_id": "y", "dq_flag": False}])

    out = pj.read_player_games(S(), pd.DataFrame({"game_id": ["g1"], "game_date": ["2026-11-03"]}))
    assert calls[-1] is None and "starter" in out.columns and out["starter"].notna().all()
