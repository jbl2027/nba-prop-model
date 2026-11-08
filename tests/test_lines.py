"""Prop line collector: parsing (main lines, Underdog multiplier), change-only storage, closing snapshot,
request cap, events-list caching, exits that make no PropLine call. No network (fake client, local store)."""
import datetime as dt

import pandas as pd
import pytest

from nbaprops import lines
from nbaprops.pipeline.store import LocalStore

UTC = dt.timezone.utc
TIP = pd.Timestamp("2026-10-20T23:00Z")


def outcome(name, point, price, pid="nba:1628369", who="Jayson Tatum", mult=None, changed="2026-10-20T15:00:00Z"):
    return {"name": name, "description": who, "price": price, "point": point, "player_id": pid,
            "payout_multiplier": mult, "last_change_at": changed}


def odds(over=-110, line=26.5, ud_mult=1.0):
    pts = lambda: [outcome("Over", line, over), outcome("Under", line, -110)]
    return {"bookmakers": [
        {"key": "draftkings", "markets": [
            {"key": "player_points", "line_type": "main", "suspended_at": None, "outcomes": pts()},
            {"key": "player_points", "line_type": "milestone", "outcomes": [outcome("25+", None, -200)]},
            {"key": "player_points", "line_type": "main", "period": "q1", "outcomes": pts()},
            {"key": "player_blocks", "line_type": "main", "outcomes": pts()}]},
        {"key": "underdog", "markets": [
            {"key": "player_rebounds", "line_type": "main", "outcomes": [
                outcome("Over", 8.5, 107, mult=1.07), outcome("Under", 8.5, -132, mult=0.89)]},
            {"key": "player_assists", "line_type": "main", "outcomes": [
                outcome("Over", 5.5, -112, mult=ud_mult), outcome("Under", 5.5, -112, mult=ud_mult)]}]},
        {"key": "fanatics", "markets": [{"key": "player_assists", "line_type": "main", "outcomes": [   # never moves
            outcome("Over", 5.5, -112), outcome("Under", 5.5, -112)]},
            {"key": "player_points", "line_type": "main", "outcomes": [        # lopsided leftover order: dropped
                outcome("Over", 24.5, 733), outcome("Under", 24.5, -99900)]}]},
        {"key": "bovada", "markets": [{"key": "player_points", "line_type": "main", "outcomes": pts()}]}]}


class Fake:
    def __init__(self, payload, events_ok=True):
        self.payload, self.requests, self.daily_used, self.calls = payload, 0, None, []
        self.events_ok = events_ok

    def events(self):
        self.requests += 1
        self.calls.append("events")
        return 200, [{"id": 99, "home_team_id": "nba:1610612752", "away_team_id": "nba:1610612755",
                      "commence_time": "2026-10-20T23:00:00Z", "is_outright": False},
                     {"id": 98, "home_team_id": "nba:1610612752", "away_team_id": "nba:1610612738",   # junk event
                      "commence_time": "2026-10-20T19:00:00Z", "is_outright": False}]

    def event_odds(self, event_id):
        self.requests += 1
        self.calls.append(f"odds:{event_id}")
        return 200, self.payload


@pytest.fixture
def env(tmp_path, monkeypatch):
    games = [{"game_id": "g1", "home": "NYK", "away": "PHI", "tip_utc": TIP, "game_date": "2026-10-20"}]
    monkeypatch.setattr(lines, "open_games", lambda d, now: [g for g in games if g["tip_utc"] > pd.Timestamp(now)])
    monkeypatch.setattr(lines, "player_maps", lambda: ({"nba:1628369": "1628369"}, {}))
    monkeypatch.setattr(lines, "roster_names", lambda teams, e2n: {})
    return LocalStore(tmp_path), games


def at(h, m=0):
    return dt.datetime(2026, 10, 20, h, m, tzinfo=UTC)


def test_parse_keeps_main_lines_of_our_books(monkeypatch):
    rows, unmapped = lines.parse_odds(odds(), {"game_id": "g1", "home": "NYK", "away": "PHI"}, at(15), False,
                                      {"nba:1628369": "1628369"}, {})
    got = {(r["book"], r["market"]): r for r in rows}
    assert set(got) == {("draftkings", "pts"), ("fanatics", "ast")}   # no milestone/q1/blocks/bovada/underdog, no -99900
    # underdog (dropped 2026-10-29) keeps its 1.0x-payout guard if it's ever added back
    monkeypatch.setattr(lines, "BOOKS", [*lines.BOOKS, "underdog"])
    rows, _ = lines.parse_odds(odds(), {"game_id": "g1", "home": "NYK", "away": "PHI"}, at(15), False,
                               {"nba:1628369": "1628369"}, {})
    assert ("underdog", "ast") in {(r["book"], r["market"]) for r in rows}
    assert ("underdog", "reb") not in {(r["book"], r["market"]) for r in rows}     # UD 1.07x
    assert got[("draftkings", "pts")]["over_price"] == -110 and got[("draftkings", "pts")]["under_price"] == -110
    assert got[("draftkings", "pts")]["player_key"] == "1628369" and not unmapped


def test_change_only_storage_then_closing_stores_everything(env):
    store, _ = env
    r1 = lines.run(store, now_utc=at(14, 5), client=Fake(odds()))
    assert r1["rows_inserted"] == 2 and r1["requests"] == 2                  # events list + 1 game
    c2 = Fake(odds())
    r2 = lines.run(store, now_utc=at(14, 35), client=c2)
    assert r2["rows_inserted"] == 0 and c2.calls == ["odds:99"]             # mapping cached: no events call
    r3 = lines.run(store, now_utc=at(15, 5), client=Fake(odds(over=-120)))
    assert r3["rows_inserted"] == 1                                         # only the DK points price moved
    r4 = lines.run(store, now_utc=at(22, 35), client=Fake(odds(over=-120)))  # 25 min before tip
    assert r4["rows_inserted"] == 2 and r4["games"][0]["closing"]
    pl = pd.read_parquet(store.root / "prop_lines.parquet")
    assert len(pl) == 5 and pl["is_closing"].sum() == 2 and "player_name" not in pl
    snaps = pd.read_parquet(store.root / "prop_snapshots.parquet")
    assert snaps["minutes_to_tip"].min() == pytest.approx(25.0, abs=0.5)
    assert pd.read_parquet(store.root / "prop_players.parquet")["player_name"].tolist() == ["Jayson Tatum"]
    use = pd.read_parquet(store.root / "prop_api_usage.parquet")
    assert int(use["requests"].iloc[0]) == 5


def test_cap_skips_and_is_logged(env):
    store, _ = env
    r = lines.run(store, now_utc=at(14, 5), client=Fake(odds()), cap=1)       # events list uses the only request
    assert r["status"] == "cap_reached" and "cap 1 reached" in r["detail"]
    c = Fake(odds())
    r2 = lines.run(store, now_utc=at(14, 35), client=c, cap=1)
    assert r2["status"] == "cap_reached" and c.calls == []
    assert pd.read_parquet(store.root / "prop_api_usage.parquet")["cap_hit_utc"].notna().all()


def test_no_propline_call_before_window_or_without_open_games(env):
    store, _ = env
    c = Fake(odds())
    assert lines.run(store, now_utc=at(10, 30), client=c)["status"] == "before_window"   # 6:30 AM EDT
    assert lines.run(store, now_utc=at(23, 30), client=c)["status"] == "no_games"        # tipped
    assert c.calls == []


def test_recent_snapshot_skips_duplicate_trigger_but_not_closing(env):
    store, _ = env
    lines.run(store, now_utc=at(14, 3), client=Fake(odds()))
    c = Fake(odds())
    r = lines.run(store, now_utc=at(14, 7), client=c)                        # backup cron 4 min after the scheduler
    assert c.calls == [] and "snapshotted < 10 min ago: PHI@NYK" in r["detail"]
    lines.run(store, now_utc=at(22, 25), client=Fake(odds()))               # 35 min before tip: not closing
    c = Fake(odds())
    assert lines.run(store, now_utc=at(22, 33), client=c)["games"][0]["closing"] and c.calls == ["odds:99"]
    c = Fake(odds())
    lines.run(store, now_utc=at(22, 37), client=c)                           # closing already taken 4 min ago
    assert c.calls == []
    c = Fake(odds())
    assert lines.run(store, now_utc=at(22, 50), client=c)["games"][0]["closing"]   # pre-tip run 10 min before tip
    assert c.calls == ["odds:99"]


def test_pretip_runs_despite_recent_slot_snapshot(env):
    store, _ = env
    lines.run(store, now_utc=at(22, 37), client=Fake(odds()))               # :37 slot, 23 min before the 23:00 tip
    c = Fake(odds())
    r = lines.run(store, now_utc=at(22, 47), client=c)                       # pre-tip trigger 10 min later (< MIN_GAP)
    assert c.calls == ["odds:99"] and r["games"][0]["closing"] and r["games"][0]["minutes_to_tip"] == 13.0
    c = Fake(odds())
    lines.run(store, now_utc=at(22, 50), client=c)                           # a second trigger in the window: skipped
    assert c.calls == []


def test_due_anyway_windows():
    assert lines.due_anyway(35, 28) and lines.due_anyway(23, 13) and lines.due_anyway(40, 12)
    assert not lines.due_anyway(23, 26) and not lines.due_anyway(13, 10) and not lines.due_anyway(60, 50)


def test_match_events_needs_teams_and_time():
    g = [{"game_id": "g1", "home": "NYK", "away": "PHI", "tip_utc": TIP}]
    m = lines.match_events(g, Fake(None).events()[1])
    assert m["g1"]["id"] == 99


def test_classify_kinds():
    k = {"game_id": "g", "book": "draftkings", "market": "pts", "propline_player_id": "nba:1"}
    row = lambda line, over, susp=False: {**k, "line": line, "over_price": over, "under_price": -110, "suspended": susp}
    last = pd.DataFrame([row(26.5, -110)])
    kind = lambda rows, closing=False: [r["change_kind"] for r in lines.classify(rows, last, closing)]
    assert kind([row(26.5, -110)]) == [] and kind([row(26.5, -110)], closing=True) == ["unchanged"]
    assert kind([row(26.5, -120)]) == ["price"] and kind([row(27.5, -110)]) == ["line"]
    assert kind([row(26.5, -110, True)]) == ["suspension"]
    assert [r["change_kind"] for r in lines.classify([row(26.5, -110)], pd.DataFrame(), False)] == ["opening"]


def test_prune_archives_verifies_then_deletes_only_price_ticks(env):
    store, _ = env
    for t, over in ((at(14, 5), -110), (at(14, 35), -115), (at(15, 5), -120), (at(15, 35), -120)):
        lines.run(store, now_utc=t, client=Fake(odds(over=over)))
    lines.run(store, now_utc=at(18, 5), client=Fake(odds(over=-120, line=27.5)))   # line move
    lines.run(store, now_utc=at(22, 35), client=Fake(odds(over=-125, line=27.5)))  # closing
    pl = pd.read_parquet(store.root / "prop_lines.parquet")
    kinds = pl["change_kind"].value_counts().to_dict()
    assert kinds == {"opening": 2, "price": 3, "line": 1, "unchanged": 1}    # 1 price row is a closing row: kept
    bucket = lines.LocalBucket(store.root)
    assert lines.prune(store, bucket, now_utc=dt.datetime(2026, 11, 9, 12, tzinfo=UTC)) == []   # default: 90 days
    assert lines.prune(store, bucket, now_utc=dt.datetime(2026, 11, 2, 12, tzinfo=UTC), keep_days=14) == []
    logs = lines.prune(store, bucket, now_utc=dt.datetime(2026, 11, 9, 12, tzinfo=UTC), keep_days=14)
    assert len(logs) == 1 and logs[0]["status"] == "ok" and logs[0]["week"] == "2026-W43"
    assert logs[0]["rows_archived"] == logs[0]["rows_in_file"] == logs[0]["rows_deleted"] == 2
    left = pd.read_parquet(store.root / "prop_lines.parquet")
    assert not ((left["change_kind"] == "price") & ~left["is_closing"]).any() and len(left) == len(pl) - 2
    assert ((left["change_kind"] == "price") & left["is_closing"]).sum() == 1          # closing price row kept
    arch = pd.read_parquet(store.root / "archive" / "prop_lines_archive" / "2026-W43.parquet")
    assert len(arch) == 2 and set(arch["change_kind"]) == {"price"}
    assert lines.prune(store, bucket, now_utc=dt.datetime(2026, 11, 16, 12, tzinfo=UTC)) == []   # idempotent
    assert len(pd.read_parquet(store.root / "prop_prunes.parquet")) == 1


def test_script_summaries_render():
    from scripts import lines as cli
    assert "No week older" in cli.prune_md([])
    log = {"week": "2026-W43", "games": 3, "rows_archived": 2, "rows_in_file": 2, "rows_deleted": 2, "status": "ok",
           "file_path": "archive/prop_lines_archive/2026-W43.parquet", "detail": None}
    assert "2026-W43" in cli.prune_md([log])
    r = {"run_id": "r", "et_date": "2026-10-20", "status": "ok", "requests": 1, "usage_today": 1, "propline_used": 1,
         "rows_inserted": 1, "rows_unchanged": 0, "games": [{"game": "PHI@NYK", "tip_et": "19:00", "minutes_to_tip": 27,
                                                             "closing": True, "http": 200, "lines": 1, "inserted": 1}]}
    assert "PHI@NYK" in cli.summary_md(r)


def test_refresh_dashboard_reports_and_never_raises(monkeypatch):
    import requests
    from nbaprops import db
    calls = []
    monkeypatch.setattr(db, "rpc", lambda fn, **a: calls.append((fn, a)) or {"games": 3, "ms": 250})
    assert lines.refresh_dashboard(dt.date(2026, 10, 21)) == "Dashboard store refreshed: 3 games in 250 ms."
    assert calls == [("refresh_dashboard_store", {"p_dates": ["2026-10-21"], "p_caller": "lines"})]

    def boom(fn, **a):
        r = requests.Response(); r.status_code = 500
        raise requests.HTTPError(response=r)
    monkeypatch.setattr(db, "rpc", boom)
    assert "failed (HTTPError 500)" in lines.refresh_dashboard(dt.date(2026, 10, 21))


def test_real_main_drops_placeholders():
    assert lines.real_main("draftkings", [-112, -108]) and lines.real_main("draftkings", [None, -150])
    assert lines.real_main("draftkings", [-800, 500]) and not lines.real_main("fanduel", [-99900, 2500])


def test_prune_alt_archives_price_ticks_after_14_days(env):
    store, _ = env
    store.upsert("prop_events", pd.DataFrame([{"game_id": "g1", "propline_event_id": "99", "game_date": "2026-10-20",
                                               "tip_utc": TIP.isoformat(), "home": "NYK", "away": "PHI",
                                               "mapped_utc": TIP.isoformat()}]))
    base = {"game_id": "g1", "book": "draftkings", "market": "ast", "kind": "milestone", "variant": None,
            "propline_player_id": "nba:1628369", "player_key": "1628369", "line": 4.5, "under_price": None,
            "suspended": False, "book_changed_at": None}
    rows = [{**base, "over_price": -200, "change_kind": "opening", "is_closing": False, "fetched_at": at(14).isoformat()},
            {**base, "over_price": -210, "change_kind": "price", "is_closing": False, "fetched_at": at(15).isoformat()},
            {**base, "over_price": -220, "change_kind": "price", "is_closing": False, "fetched_at": at(16).isoformat()},
            {**base, "line": 5.5, "over_price": -150, "change_kind": "opening", "is_closing": False,
             "fetched_at": at(14).isoformat()},
            {**base, "over_price": -230, "change_kind": "price", "is_closing": True, "fetched_at": at(22, 40).isoformat()}]
    store.upsert("prop_alt_lines", pd.DataFrame(rows))
    bucket = lines.LocalBucket(store.root)
    assert lines.prune_alt(store, bucket, now_utc=dt.datetime(2026, 10, 30, 12, tzinfo=UTC)) == []   # < 14 days
    logs = lines.prune_alt(store, bucket, now_utc=dt.datetime(2026, 11, 9, 12, tzinfo=UTC))
    assert len(logs) == 1 and logs[0]["status"] == "ok" and logs[0]["rows_deleted"] == 2
    assert logs[0]["file_path"] == "archive/prop_alt_lines_archive/2026-W43.parquet"
    left = pd.read_parquet(store.root / "prop_alt_lines.parquet")
    assert len(left) == 3 and set(left["change_kind"]) == {"opening", "price"} and left["is_closing"].sum() == 1
    arch = pd.read_parquet(store.root / "archive" / "prop_alt_lines_archive" / "2026-W43.parquet")
    assert len(arch) == 2 and set(arch["over_price"]) == {-210, -220}
    assert lines.prune(store, bucket, now_utc=dt.datetime(2026, 11, 9, 12, tzinfo=UTC), keep_days=14) == []  # main untouched
