"""Data quality gate: points reconciliation, blank-stats detection, retry, cdn fallback, never blocking."""
import pandas as pd
import requests

from nbaprops import quality, tables


def _summ(rows_by_team, scores):
    """Minimal ESPN summary: team id 2 = BOS (home), 18 = NYK (away)."""
    ids = {"BOS": "2", "NYK": "18"}
    keys = ["minutes", "fieldGoalsMade-fieldGoalsAttempted", "threePointFieldGoalsMade-threePointFieldGoalsAttempted",
            "freeThrowsMade-freeThrowsAttempted", "offensiveRebounds", "defensiveRebounds", "assists", "steals",
            "blocks", "turnovers", "fouls", "points"]
    players = []
    for team, plist in rows_by_team.items():
        ath = []
        for pid, pts in plist:
            stats = [] if pts is None else ["30", f"{pts // 2}-{pts}", "0-0", "0-0", "1", "2", "3", "0", "0", "1", "2", str(2 * (pts // 2))]
            ath.append({"athlete": {"id": pid, "displayName": f"P{pid}"}, "starter": True, "stats": stats,
                        "didNotPlay": False})
        players.append({"team": {"id": ids[team]}, "statistics": [{"keys": keys, "athletes": ath}]})
    comps = [{"team": {"id": ids[t]}, "score": str(s), "homeAway": "home" if t == "BOS" else "away"}
             for t, s in scores.items()]
    return {"boxscore": {"players": players}, "header": {"competitions": [{"competitors": comps}]}}


def _cdn(players_by_team, scores):
    def team(tri, plist):
        return {"teamTricode": tri, "score": scores[tri], "players": [
            {"personId": pid, "name": f"N{pid}", "played": "1", "starter": "1", "statistics": {
                "minutes": "PT30M00.00S", "twoPointersMade": pts // 2, "twoPointersAttempted": pts,
                "threePointersMade": 0, "threePointersAttempted": 0, "freeThrowsMade": 0, "freeThrowsAttempted": 0,
                "reboundsOffensive": 1, "reboundsDefensive": 2, "assists": 3, "steals": 0, "blocks": 0,
                "turnovers": 1, "foulsPersonal": 2, "points": 2 * (pts // 2)}} for pid, pts in plist]}
    return {"homeTeam": team("BOS", players_by_team["BOS"]), "awayTeam": team("NYK", players_by_team["NYK"])}


N2E = {1: "e1", 2: "e2", 3: "e3", 4: "e4"}


def test_clean_game_passes():
    s = _summ({"BOS": [("e1", 10), ("e2", 20)], "NYK": [("e3", 30), ("e4", 4)]}, {"BOS": 30, "NYK": 34})
    res = quality.resolve_game("g", "E", lambda refresh: s, N2E)
    assert res["dq"] == [] and not any(r["dq_flag"] for r in res["rows"])
    assert {r["nba_player_id"] for r in res["rows"]} == {1, 2, 3, 4}


def test_blank_stats_flagged_then_fixed_by_cdn(monkeypatch):
    # ESPN blanks player 2 (stat-less row) -> BOS points do not add up; reference says he played 30 min
    s = _summ({"BOS": [("e1", 10), ("e2", None)], "NYK": [("e3", 30), ("e4", 4)]}, {"BOS": 30, "NYK": 34})
    calls = []
    monkeypatch.setattr(quality, "_cdn_ok", True)
    cdn = _cdn({"BOS": [(1, 10), (2, 20)], "NYK": [(3, 30), (4, 4)]}, {"BOS": 30, "NYK": 34})
    res = quality.resolve_game("g", "E", lambda refresh: calls.append(refresh) or s, N2E,
                               ref_minutes={"BOS": {1: 30.0, 2: 30.0}}, get_cdn=lambda: cdn)
    assert calls == [False, True]  # retried ESPN once before falling back
    checks = {d["check"] for d in res["dq"]}
    assert checks == {"pts_sum_mismatch", "blank_stats_played_elsewhere"}
    assert all(d["status"] == "fixed" and d["resolution"] == "cdn" for d in res["dq"])
    bos = [r for r in res["rows"] if r["team"] == "BOS"]
    assert {r["source"] for r in bos} == {"cdn"} and sum(r["pts"] for r in bos) == 30
    assert res["team_source"] == {"BOS": "cdn", "NYK": "espn"}
    assert not any(r["dq_flag"] for r in res["rows"])


def test_unfixable_team_game_is_flagged_not_dropped(monkeypatch):
    s = _summ({"BOS": [("e1", 10), ("e2", None)], "NYK": [("e3", 30), ("e4", 4)]}, {"BOS": 30, "NYK": 34})
    monkeypatch.setattr(quality, "_cdn_ok", False)  # e.g. 403 from GitHub Actions
    res = quality.resolve_game("g", "E", lambda refresh: s, N2E, get_cdn=lambda: 1 / 0)
    assert [d["status"] for d in res["dq"]] == ["open"]
    assert all(r["dq_flag"] for r in res["rows"] if r["team"] == "BOS")
    assert not any(r["dq_flag"] for r in res["rows"] if r["team"] == "NYK")


def test_missing_box_never_raises(monkeypatch):
    monkeypatch.setattr(quality, "_cdn_ok", False)

    def gone(refresh):
        raise requests.HTTPError("404 Client Error")
    res = quality.resolve_game("g", "E", gone, N2E)
    assert res["rows"] == [] and res["summary"] is None
    assert [(d["check"], d["status"], d["attempts"]) for d in res["dq"]] == [("no_espn_box", "open", 2)]


def test_cdn_minutes_rounded_like_espn():
    assert quality._minutes("PT31M33.00S") == 32
    assert quality._minutes("PT31M29.00S") == 31
    assert quality._minutes("") == 0


def test_line_sign_and_context():
    g = {"game_id": "1", "home": "LAL", "away": "BOS"}
    ln = {"source": "espn_core", "provider": "x", "total": 230.5}
    assert tables.line_record(g, {**ln, "details": "LAL -7.5"}, None)["spread_home"] == -7.5
    assert tables.line_record(g, {**ln, "details": "BOS -3"}, None)["spread_home"] == 3.0
    assert tables.line_record(g, {**ln, "details": "EVEN"}, None)["spread_home"] == 0.0

    games = pd.DataFrame([
        dict(game_id="a", season="s", home="DEN", away="BOS", venue_id="892", neutral_site=False,
             game_date="2025-11-01", tip_utc=pd.Timestamp("2025-11-02T02:00Z")),
        dict(game_id="b", season="s", home="LAL", away="DEN", venue_id="1841", neutral_site=False,
             game_date="2025-11-02", tip_utc=pd.Timestamp("2025-11-03T03:30Z")),
    ])
    c = tables.team_context(games).set_index(["game_id", "team"])
    den = c.loc[("b", "DEN")]
    assert den["days_rest"] == 0 and den["b2b"] and den["b2b_seq"] == "HA"
    assert 1300 < den["travel_km"] < 1400 and den["tz_shift_h"] == -1
    assert c.loc[("a", "BOS"), "high_altitude_visit"] and not c.loc[("a", "DEN"), "high_altitude_visit"]
    assert pd.isna(c.loc[("a", "DEN"), "days_rest"])
