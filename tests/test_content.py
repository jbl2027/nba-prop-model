import datetime as dt

import pandas as pd

from nbaprops.content import cards
from nbaprops.content.picks import (american_profit, build_candidates, default_selection, grade, key_absences,
                                    log_features, red_flags, units)
from scripts.content import reconcile, record

DAY = dt.date(2026, 10, 25)


def game(d, pts, mins=34, season="2026-27", played=True, opp="CHI"):
    return {"game_date": d, "season": season, "season_type": "regular", "played": played, "min": mins, "pts": pts,
            "opponent": opp, "game_id": d}


def clean(**kw):
    c = {"p_play": 0.97, "injury_status": None, "confidence": "normal", "book_count": 5, "edge_ratio": 2.0,
         "proj_min": 33.0, "l5_min": 33.5, "l10_avg": 22.0, "line": 20.5, "side": "over", "season_games": 3,
         "season_hits": 2, "l10_n": 10, "teammates_out": []}
    c.update(kw)
    return c


def test_log_features_uses_games_before_day_newest_last():
    log = [game("2026-10-25", 40), game("2026-10-23", 23), game("2026-10-21", 20), game("2026-04-10", 15, season="2025-26")]
    f = log_features(log, "pts", 17.5, "over", DAY)
    assert f["l10_vals"] == [15.0, 20.0, 23.0]          # same-day game excluded, oldest -> newest
    assert f["l10_hits"] == 2 and f["season_games"] == 2 and f["season_hits"] == 2
    assert f["season_avg"] == 21.5 and f["season_avg_label"].startswith("This season")


def test_red_flags():
    assert red_flags(clean()) == []
    assert any("P(play)" in x for x in red_flags(clean(p_play=0.8)))
    assert any("thin market" in x for x in red_flags(clean(book_count=2)))
    assert any("books likely know" in x for x in red_flags(clean(edge_ratio=5.1)))
    # under that leans on fewer minutes than he's been playing
    assert any("minutes carry" in x for x in red_flags(clean(side="under", proj_min=33.0, l5_min=38.4, l10_avg=19.0)))
    # the same gap on an over is conservative, not a flag
    assert not any("minutes" in x for x in red_flags(clean(side="over", proj_min=33.0, l5_min=36.0)))
    assert any("teammate out" in x for x in red_flags(clean(side="under", l10_avg=19.0, teammates_out=["Paolo Banchero"])))
    assert not any("teammate" in x for x in red_flags(clean(teammates_out=["Paolo Banchero"])))
    assert any("this season 0/2" in x for x in red_flags(clean(season_games=2, season_hits=0)))
    assert any("recent form" in x for x in red_flags(clean(side="under", line=20.5, l10_avg=25.0)))


def test_key_absences_only_recent_rotation_players():
    proj = pd.DataFrame([
        {"player_key": "1", "player_name": "Starter Out", "team": "ORL", "min": 33.0, "p_play": 0.0},
        {"player_key": "2", "player_name": "Long Injury", "team": "ORL", "min": 30.0, "p_play": 0.0},
        {"player_key": "3", "player_name": "Bench Out", "team": "ORL", "min": 12.0, "p_play": 0.0},
        {"player_key": "4", "player_name": "Playing", "team": "ORL", "min": 34.0, "p_play": 0.98}])
    out = key_absences(proj, {"1": "2026-10-23", "2": "2026-04-01", "3": "2026-10-23", "4": "2026-10-23"}, DAY)
    assert out == {"ORL": ["Starter Out"]}


def edges_frame():
    base = {"game_date": "2026-10-25", "tip_utc": "2026-10-25T23:00:00+00:00", "opponent": "MIN", "line": 17.5,
            "projection": 19.7, "edge_ratio": 1.5, "book_count": 5, "confidence": "normal", "p_play": 0.97,
            "injury_status": None, "projection_version": "morning", "flagged": True, "suspended": False,
            "best_book": "betmgm", "best_price": -125, "best_line": 17.5, "model_side": "over", "market": "pts",
            "offers": [{"book": "betmgm", "line": 17.5, "price": -125}, {"book": "draftkings", "line": 18.5, "price": -109},
                       {"book": "prizepicks", "line": 17.5, "price": -119}]}
    rows = [dict(base, game_id="g1", matchup="TOR @ MIN", team="TOR", player_key="a", player_name="A"),
            dict(base, game_id="g2", matchup="LAC @ OKC", team="LAC", player_key="b", player_name="B", edge_ratio=1.2),
            dict(base, game_id="g3", matchup="IND @ BKN", team="IND", player_key="c", player_name="C", p_play=0.5)]
    return pd.DataFrame(rows)


def test_build_candidates_and_default_selection():
    logs = {k: [game(f"2026-10-{d:02d}", 22) for d in (23, 21, 19)] +
               [game(f"2026-04-{d:02d}", 21, season="2025-26") for d in range(1, 8)] for k in "abc"}
    proj = pd.DataFrame([{"player_key": k, "min": 34.0} for k in "abc"])
    c = build_candidates(DAY, edges_frame(), proj, logs)
    assert list(c["player_key"][:2]) == ["a", "b"] and not c.set_index("player_key").at["c", "clean"]
    a = c.set_index("player_key").loc["a"]
    assert (a["sb_book"], a["sb_line"], a["sb_price"]) == ("betmgm", 17.5, -125)   # best line among sportsbooks
    c["key"] = c["player_key"] + "|" + c["market"] + "|" + c["side"]
    sel = default_selection(c)
    assert sel["potd"] == "a|pts|over" and sel["props"] == ["b|pts|over"] and sel["parlay"] == ["b|pts|over"]
    # agent keys that left the board are replaced by rules
    r = reconcile({"potd": "zz|pts|over", "props": ["b|pts|over"], "parlay": []}, c)
    assert r["potd"] == "a|pts|over" and r["props"] == ["b|pts|over"] and "parlay" not in r   # parlay: built by code


def test_grade_units_record():
    assert grade("over", 17.5, 20, True) == "win" and grade("under", 17.5, 20, True) == "loss"
    assert grade("over", 18, 18, True) == "push" and grade("over", 17.5, None, False) == "void"
    assert round(american_profit(-125), 3) == 0.8 and american_profit(150) == 1.5 and round(american_profit(None), 3) == 0.909
    assert units("loss", -125) == -1.0 and units("void", -125) == 0.0
    rec = record([{"pick_date": "2026-10-25", "tip_utc": "a", "result": "win", "units": 0.8},
                  {"pick_date": "2026-10-26", "tip_utc": "a", "result": "push", "units": 0},
                  {"pick_date": "2026-10-27", "tip_utc": "a", "result": "win", "units": 0.9}])
    assert (rec["wins"], rec["losses"], rec["pushes"], rec["streak"]) == (2, 0, 1, "W2")


def test_bars_svg_handles_missing_opponents():
    svg = cards.bars_svg([10, 20, 30], 15, "over", [], labels=False)
    assert svg.count("<rect") == 3


def test_weekly_parts_and_card():
    import pandas as pd
    from scripts.content import weekly_parts
    sunday = dt.date(2026, 11, 1)
    picks = pd.DataFrame([
        {"pick_date": "2026-10-26", "kind": "potd", "player_name": "RJ Barrett", "side": "over", "line": 17.5,
         "stat_label": "PTS", "result": "win", "units": 0.8, "tip_utc": "a"},
        {"pick_date": "2026-10-27", "kind": "potd", "player_name": "Luka Doncic", "side": "under", "line": 8.5,
         "stat_label": "AST", "result": "loss", "units": -1.0, "tip_utc": "a"},
        {"pick_date": "2026-10-27", "kind": "prop", "player_name": "X", "side": "over", "line": 3.5,
         "stat_label": "AST", "result": "win", "units": 0.9, "tip_utc": "a"},
        {"pick_date": "2026-10-19", "kind": "potd", "player_name": "Old", "side": "over", "line": 1.5,
         "stat_label": "AST", "result": "win", "units": 0.9, "tip_utc": "a"}])
    s = pd.DataFrame([{"period": "last_7_days", "to_date": "2026-11-01", "picks": 10, "wins": 6, "losses": 4,
                       "hit_rate": 0.6, "units": 1.5}])
    w = weekly_parts(picks, sunday, s)
    assert w["week_label"] == "10/26-11/1" and [d["dow"] for d in w["days"]][0] == "MON"
    assert (w["wk"]["wins"], w["wk"]["losses"]) == (1, 1) and w["alltime"]["wins"] == 2 and w["props"]["wins"] == 1
    assert w["days"][2]["pick"] is None and w["site7"]["picks"] == 10
    html = cards.weekly_card(**w)
    assert "RECEIPTS" in html.upper() and "Barrett" in html


def test_shortlist_stored_as_json_array(monkeypatch, tmp_path):
    """content_shortlists.candidates must be a JSON array (a JSON string broke the agent RPC and ops.content_tick)."""
    import json as _json
    import scripts.content as sc
    from nbaprops import db
    cands = pd.DataFrame([{c: None for c in sc.SHORTLIST_COLS}])
    cands["key"], cands["projection_version"], cands["clean"], cands["flags"] = "a|pts|over", "morning", True, [[]]
    sent = {}
    monkeypatch.setattr(sc, "load_candidates", lambda day: cands)
    monkeypatch.setattr(sc, "out_dir", lambda day: tmp_path)
    monkeypatch.setattr(db, "upsert", lambda table, df, on: sent.update(rows=db.records(df)))
    sc.cmd_shortlist(DAY, "supabase", force=True)
    stored = sent["rows"][0]["candidates"]
    assert isinstance(stored, list) and stored[0]["key"] == "a|pts|over"
    assert _json.loads(_json.dumps(sent["rows"]))[0]["candidates"][0]["clean"] is True


def test_agent_copy_checks_and_fallback():
    from nbaprops.content import captions as cap
    posts = [{"name": "potd", "platform": "reddit", "title": "T", "body": "template", "image": "potd.png"},
             {"name": "potd", "platform": "x", "body": "template", "image": "potd.png"},
             {"name": "props_thread_1", "platform": "x", "body": "template", "image": "prop1.png"},
             {"name": "parlay", "platform": "instagram", "body": "template", "image": "parlay.png"}]
    rec = {"wins": 3, "losses": 1, "pushes": 0, "units": 1.6}
    copy = {"potd": {"reddit": "Barrett has cleared 17.5 in 10 straight. BetMGM is the only book still at 17.5.",
                     "x": "This is a LOCK"},
            "props": {"x_thread": ["x" * 400]},
            "parlay": {"instagram": "Three overs tonight.\n\n#NBA"}}
    out = {(p["name"], p["platform"]): p["body"] for p in cap.apply_copy(posts, copy, rec)}
    assert out[("potd", "reddit")].startswith("Record: 3-1\n")              # POTD record without units
    assert out[("potd", "x")] == "template"                      # banned phrase -> template kept
    assert out[("props_thread_1", "x")] == "template"            # over 280 -> template kept
    assert out[("parlay", "instagram")].rstrip().endswith("#NBA")
    assert cap.check_copy("see theproppredictor.com", "reddit") and cap.check_copy("fine text", "reddit") is None
    assert cap.apply_copy(posts, None) is posts


def test_finalize_and_props_record_line():
    from nbaprops.content import captions as cap
    t = "**Record: 1-0**\n\n**Pick**: why.\n\nEvery pick graded. 21+. Not betting advice."
    assert cap.finalize(t, "reddit") == "Record: 1-0\n\nPick: why.\n\nEvery pick graded."
    assert cap.finalize("For entertainment. 21+. Not betting advice.\n\n#NBA", "instagram") == "#NBA"
    assert "**" in cap.finalize("**x**", "x")                       # bold only stripped on Reddit
    rec = lambda w, l, p=0, u=0.0: {"wins": w, "losses": l, "pushes": p, "units": u, "streak": ""}
    assert cap.props_record_line(rec(0, 0), None) is None
    # the user's posted format (2026-11-14): bold record line, blank line, last night with bold record + units + mark
    assert cap.props_record_line(rec(12, 8, u=3.14), rec(3, 1, u=1.97)) == \
        "**Record: 12-8, +3.14u, +15.7% ROI**\n\nSolid day yesterday, went **3-1.** **(+1.97u)** ✅"
    assert cap.props_record_line(rec(5, 5), rec(1, 3, u=-2.1), salt=1) == "**Record: 5-5, +0.00u, +0.0% ROI**\n\nWent **1-3** last night. **(-2.10u)** ❌"
    assert "Swept on 10/27, **4 for 4.**" in cap.props_record_line(rec(5, 5), rec(4, 0), "Last slate (10/27)")
    assert cap.props_record_line(rec(5, 5), rec(2, 2)).endswith("Went **2-2** last night.")     # 0 units: no units, no mark
    assert cap.props_record_line(rec(12, 8), None, since="Nov 8") == "**Record: 12-8, +0.00u, +0.0% ROI**"
    assert cap.props_record_line(rec(46, 31, u=7.85), None) == "**Record: 46-31, +7.85u, +10.2% ROI**"
    assert cap.props_record_line(rec(3, 5, 1, u=-2.5), None) == "**Record: 3-5-1, -2.50u, -27.8% ROI**"
    f = cap.props_footer({"picks": 492, "wins": 279, "losses": 213, "pushes": 0, "units": 32.7, "roi": 0.0665, "clv_beat": 0.6592})
    assert f.endswith("This season that's **279-213**, **+32.7 units**, **+6.7% ROI**, and we've beaten the closing line **66%** of the time.")
    assert cap.finalize(f, "reddit", "props") == f                                  # number bold survives finalize
    assert cap.props_footer({"picks": 0}) is None
    from nbaprops.content import slop
    assert not slop.hits(f)
    for s_ in range(6):                                  # every wording passes our own AI-ism check
        for last in (rec(4, 0), rec(3, 1), rec(2, 2), rec(1, 3)):
            assert not slop.hits(cap.props_record_line(rec(12, 8), last, salt=s_))
    # the agent's props post always gets our record line on top, even when its text says "records"
    posts = [{"name": "props", "platform": "reddit", "body": "template", "image": "p.png"}]
    line = "Season record: 1-0. Last night: 1-0, clean sweep."
    out = cap.apply_copy(posts, {"props": {"reddit": "Both teams are 0-4, so I ignored records.\n\nTatum under."}},
                         None, line)
    assert out[0]["body"].startswith(line + "\n\nBoth teams are 0-4")
    out = cap.apply_copy(posts, {"props": {"reddit": "Overall record: 9-9 (+1u).\n\nTatum under."}}, None, line)
    assert out[0]["body"] == line + "\n\nTatum under."                    # agent's own record line replaced


def test_grade_open_upserts_full_rows(monkeypatch):
    """Grading must send whole rows: a partial upsert fails the NOT NULL checks on insert (2026-10-27 outage)."""
    import scripts.content as sc
    from nbaprops import db
    pick = {"pick_date": "2026-10-26", "kind": "prop", "player_key": "1", "player_name": "A", "game_id": "g1",
            "tip_utc": "2026-10-26T23:00:00+00:00", "market": "pts", "side": "under", "line": 28.5, "price": -115.0,
            "book": "betmgm", "projection": 24.3, "proj_version": "morning", "note": None, "chosen_by": "agent",
            "recorded_at": "2026-10-26T15:13:00+00:00", "result": None, "actual": None, "units": None, "graded_at": None}
    sent = {}
    monkeypatch.setattr(db, "exists", lambda t: True)
    monkeypatch.setattr(db, "select", lambda *a, **k: pd.DataFrame([pick]))
    monkeypatch.setattr(db, "rpc", lambda *a, **k: [{"game_id": "g1", "played": True, "pts": 23}])
    monkeypatch.setattr(db, "upsert", lambda table, df, on: sent.update(rows=df.to_dict("records")))
    sc.grade_open("supabase", dt.date(2026, 10, 26))
    row = sent["rows"][0]
    assert row["result"] == "win" and row["actual"] == 23 and row["player_name"] == "A" and row["tip_utc"]


def test_props_bold_and_rotowire_scrub():
    from nbaprops.content import captions as cap
    body = "Overall record: 1-0.\n\n**Tatum Under 28.5 PTS (-115 BetMGM)**\n\nPer Rotowire, he sits late. (Rotowire lineups)"
    out = cap.finalize(body, "reddit", "props")
    assert "**Tatum Under 28.5 PTS (-115 BetMGM)**  \nPer" not in out and "rotowire" not in out.lower()
    assert "**Tatum Under 28.5 PTS (-115 BetMGM)**  \nHe sits late." in out      # write-up right under the header
    assert cap.finalize("Denver's a **12-point** favorite, he's **great**, went **3-1.**", "reddit", "props") == \
        "Denver's a 12-point favorite, he's great, went **3-1.**"                 # only bare numbers stay bold
    assert "**" not in cap.finalize("**POTD** line", "reddit", "potd")
    assert cap.scrub_sources("The Rotowire projected lineup has him at the four.") == "The projected lineup has him at the four."
    assert cap.scrub_sources("Rotowire lineup notes have him starting.") == "Projected lineup notes have him starting."


def test_potd_info_block():
    from nbaprops.content import captions as cap
    c = {"player_name": "Josh Hart", "side": "over", "market": "reb", "stat_label": "REB", "line": 6.5,
         "sb_book": "betmgm", "sb_line": 6.5, "sb_price": -145, "matchup": "NYK @ DET",
         "tip_utc": "2026-10-27T23:00:00+00:00"}
    rec = {"wins": 0, "losses": 1, "pushes": 0, "units": -1.0}
    head = cap.potd_header(c, rec, "10/28")
    posts = [{"name": "potd", "platform": "reddit", "title": "T", "body": "template", "image": "p"}]
    out = cap.finalize(cap.apply_copy(posts, {"potd": {"reddit": "Hart is **great** on the glass."}}, rec, None, head)[0]["body"],
                       "reddit", "potd")
    lines = out.splitlines()
    assert lines[0] == "**NBA Pick of the Day: 10/28**  " and "**Pick:** Josh Hart Over 6.5 Rebounds  " in lines
    assert "**Record:** 0-1  " in lines                                 # no units
    assert "**Odds:** -145 (BetMGM)" in lines and "**Sport:** NBA  " in lines
    assert "Hart is great on the glass." in out                       # bold stripped from the write-up


def x_pick(**kw):
    c = {"player_key": "1", "player_name": "Josh Hart", "side": "over", "market": "reb", "stat_label": "REB",
         "line": 6.5, "projection": 8.2, "sb_book": "betmgm", "sb_line": 6.5, "sb_price": -145, "l10_n": 10,
         "l10_hits": 8, "l10_avg": 8.1, "proj_min": 34, "offers": [{"book": "betmgm", "line": 6.5, "price": -145},
                                                                  {"book": "fanduel", "line": 7.5, "price": -110}]}
    c.update(kw)
    return c


def test_x_pick_posts_fit_and_vary():
    from nbaprops.content import xposts
    from nbaprops.content.captions import check_copy
    day = dt.date(2026, 10, 29)
    t = xposts.pick_post(x_pick(), None, day, 1)
    assert check_copy(t, "x") is None and xposts.bold("Josh Hart") in t and "#" in t
    assert "(-145 BetMGM)" in t and "others are at 7.5" in t
    # an over-long agent text drops hashtags / CTA before falling back to the template bullets
    long = "\n".join(["- " + "word " * 40] * 4)
    t2 = xposts.pick_post(x_pick(), long, day, 1)
    assert check_copy(t2, "x") is None and xposts.bold("Josh Hart") in t2
    # same day: CTAs differ across consecutive posts; different days: different label sets
    ctas = {xposts.choose(xposts.CTAS, day, 31, i) for i in range(5)}
    assert len(ctas) == 5
    assert len({xposts.choose(xposts.PICK_LABELS, day + dt.timedelta(d), 1) for d in range(14)}) > 2
    # POTD shows the record without units
    assert "(3-1)" in xposts.pick_post(x_pick(), None, day, 0, True, "3-1")


def test_pick_schedule_before_first_tip():
    from zoneinfo import ZoneInfo
    from nbaprops.content import xposts
    from scripts.content import clock_key
    et = ZoneInfo("America/New_York")
    day = dt.date(2026, 10, 29)
    w = xposts.pick_schedule(day, dt.datetime(2026, 10, 29, 10, 50, tzinfo=et), dt.datetime(2026, 10, 29, 19, 0, tzinfo=et), 5)
    assert w["potd"] == "11:00 AM" and clock_key(w["parlay"]) <= clock_key("6:30 PM")
    soon = xposts.pick_schedule(day, dt.datetime(2026, 10, 29, 10, 2, tzinfo=et), dt.datetime(2026, 10, 29, 19, 0, tzinfo=et), 5)
    assert soon["potd"] == "10:15 AM"                    # content runs right after the ~9:51 morning run (2026-11-11)
    order = [clock_key(w[k]) for k in ["potd", "question", *[f"x_prop_{i}" for i in range(1, 6)], "parlay"]]
    assert order == sorted(order) and len(set(order)) == len(order)
    early = xposts.pick_schedule(day, dt.datetime(2026, 10, 29, 10, 50, tzinfo=et), dt.datetime(2026, 10, 29, 13, 0, tzinfo=et), 5)
    assert clock_key(early["parlay"]) <= clock_key("12:30 PM")


def test_sheet_rows_last10_then_relaxed():
    from nbaprops.content import xposts
    base = dict(p_play=0.97, injury_status=None, book_count=4, line=5.5)
    rows = [dict(base, player_key=str(i), l10_n=10, l10_hits=9, edge_ratio=1.5 + i) for i in range(5)]
    rows += [dict(base, player_key="0", l10_n=10, l10_hits=8, edge_ratio=9.0),                 # same player, lower rate
             dict(base, player_key="p", l10_n=10, l10_hits=10, edge_ratio=1.0),                # 10/10 first
             dict(base, player_key="x", l10_n=10, l10_hits=10, edge_ratio=9.0, book_count=1),  # 1 book
             dict(base, player_key="q", l10_n=10, l10_hits=10, edge_ratio=9.0, p_play=0.6),    # may not play
             dict(base, player_key="y", l10_n=4, l10_hits=4, edge_ratio=9.0),                  # too few games
             dict(base, player_key="h", l10_n=10, l10_hits=10, edge_ratio=9.0, line=0.5),      # 0.5 line
             dict(base, player_key="z", l10_n=10, l10_hits=7, edge_ratio=9.0)]                 # 70%
    df = pd.DataFrame(rows)
    r, strict = xposts.sheet_rows(df)
    assert strict and [x["player_key"] for x in r] == ["p", "4", "3", "2", "1", "0"]
    assert next(x for x in r if x["player_key"] == "0")["l10_hits"] == 9                      # best row per player
    r, strict = xposts.sheet_rows(df[df["player_key"].isin(["p", "1", "z", "y"])])
    assert not strict and [x["player_key"] for x in r] == ["p", "1", "z"]


def alt_frames():
    now = dt.datetime(2026, 10, 30, 15, tzinfo=dt.timezone.utc)
    cands, alts = [], []
    for i, (vals, main, proj) in enumerate([([8, 9, 7, 10, 6, 9, 8, 7, 11, 9], 7.5, 8.6),     # REB: 5+ hit 10/10
                                            ([7, 6, 8, 5, 9, 6, 7, 8, 6, 7], 5.5, 6.9),
                                            ([30, 25, 28, 22, 31, 27, 26, 29, 24, 33], 26.5, 29.0),
                                            ([3, 4, 2, 5, 3, 4, 3, 6, 4, 3], 3.5, 4.4),
                                            ([9, 8, 10, 7, 9, 11, 8, 9, 10, 9], 8.5, 9.8)]):
        g = f"g{i % 4}"                                     # players 0 and 4 share a game
        cands.append({"key": f"p{i}|reb|over", "player_key": f"p{i}", "player_name": f"Player {i}", "team": "NYK",
                      "opponent": "DET", "matchup": "NYK @ DET", "tip_utc": f"2026-10-30T23:{i}0:00+00:00",
                      "game_id": g, "market": "reb", "stat_label": "REB", "side": "over", "line": main,
                      "projection": proj, "projection_version": "morning", "l10_vals": vals, "l10_opps": []})
        for rung, price in ((main - 2, -500), (main - 3, -900), (main - 1, -220)):
            for book in ("draftkings", "fanduel"):
                alts.append({"game_id": g, "book": book, "market": "reb", "kind": "milestone", "player_key": f"p{i}",
                             "line": rung, "over_price": price + (10 if book == "fanduel" else 0), "under_price": None,
                             "suspended": False, "fetched_at": "2026-10-30T14:07:00+00:00"})
    cands.append({**cands[0], "key": "u|reb|under", "player_key": "u", "side": "under"})      # unders never used
    return pd.DataFrame(cands), pd.DataFrame(alts), now


def test_alt_parlay_one_book_distinct_games_in_range():
    from nbaprops.content import parlay as altp
    cands, alts, now = alt_frames()
    p = altp.build(cands, alts, now)
    assert p and p["book"] in ("draftkings", "fanduel") and len(p["legs"]) in (3, 4)
    assert altp.MIN_ODDS <= p["odds"] <= altp.MAX_ODDS
    assert len({x["game_id"] for x in p["legs"]}) == len(p["legs"])                 # no same-game legs
    for x in p["legs"]:
        assert x["alt_line"] <= x["main_line"] - 1 and x["alt_line"] <= x["projection"] - 1
        assert x["hits"] / x["n"] >= 0.8 and altp.LEG_MIN <= x["price"] <= altp.LEG_MAX
        assert x["rung"] == f"{int(x['alt_line'] + 0.5)}+"
    d = 1.0
    for x in p["legs"]:
        d *= altp.dec(x["price"])
    assert abs(d - p["decimal"]) < 1e-3 and altp.american(p["decimal"]) == p["odds"]
    assert altp.signature(p) == altp.signature({**p, "odds": 999})                     # price moves keep identity
    # stale ladders (> 6 h old) or nothing priced in range -> no parlay
    assert altp.build(cands, alts, now + dt.timedelta(hours=8)) is None
    assert altp.build(cands, alts.assign(over_price=-2000), now) is None


def test_alt_parlay_record_and_reddit_block():
    from nbaprops.content import captions as cap, parlay as altp
    rows = pd.DataFrame([{"pick_date": "2026-10-30", "kind": "parlay", "result": "win"},
                         {"pick_date": "2026-10-30", "kind": "parlay", "result": "void"},
                         {"pick_date": "2026-10-31", "kind": "parlay", "result": "win"},
                         {"pick_date": "2026-10-31", "kind": "parlay", "result": "loss"},
                         {"pick_date": "2026-11-01", "kind": "parlay", "result": None},        # pending
                         {"pick_date": "2026-10-28", "kind": "parlay", "result": "loss"}])     # old model overs
    assert altp.record(rows) == {"wins": 1, "losses": 1}
    cands, alts, now = alt_frames()
    p = altp.build(cands, alts, now)
    body = cap.finalize(cap.parlay(p, {"wins": 1, "losses": 1}, "10/30")["reddit"], "reddit", "parlay")
    lines = body.splitlines()
    assert "**" not in body                       # Unicode bold, so nothing shows as literal ** (user 2026-11-01)
    assert lines[0] == cap.bold("NBA Parlay of the Day: 10/30") + "  " and cap.bold("Record:") + " 1-1  " in lines
    assert any(ln.startswith(cap.bold("Leg 1:") + " Player") for ln in lines)
    # an agent write-up's stray ** is stripped too
    assert "**" not in cap.finalize("Header\n\nTatum is **money** from three.", "reddit", "parlay")


def test_slop_flags_ai_isms_not_human_writing():
    from nbaprops.content import slop
    for t in ("Last night: 2-2, a split.", "So this is a back to back, which is the thing to watch.",
              "DraftKings sits at 6.5, a different bet.", "The catch: his minutes.", "That said, I like it.",
              "It's worth noting he sat.", "Volume — not efficiency.", "Went 2-2 last night, a split."):
        assert slop.hits(t), t
    for t in ("Going back to Maxey tonight after he made us sweat Wednesday.",
              "Maxey has scored 27, 29, 26, 32 and 28 through five games, with at least 18 shots in each.",
              "Jaylen Brown is questionable with knee soreness. If he sits, more shots go to Maxey.",
              "Give me Maxey for 25.", "TOR allows the most RPG. Paolo out. Almost a lock for 30+ minutes.",
              "Season record is 12-8 after going 3-1 last night.", "So close yet so far."):
        assert not slop.hits(t), (t, slop.hits(t))
    assert slop.fix("Volume — not efficiency. Out 3–5 games.") == "Volume, not efficiency. Out 3-5 games."
