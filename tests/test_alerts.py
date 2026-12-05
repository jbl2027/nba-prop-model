from nbaprops import alerts as A


def leg(pk, team, market="pts", side="over", p=0.6, line=20.5):
    return {"player_key": pk, "team": team, "market": market, "side": side, "p": p, "line": line}


def test_sb_decide_frozen_rule():
    assert A.sb_decide(0.09, 45) == "send"
    assert A.sb_decide(0.06, 45) == "pending"
    assert A.sb_decide(0.04, 45) == "seen"
    assert A.sb_decide(0.20, 25) == "seen"          # under 30 min to tip: never alerted


def test_auto_slip_rules():
    legs = [leg("a", "BOS", p=.70), leg("b", "BOS", p=.69), leg("c", "BOS", "reb", p=.68), leg("d", "NYK", p=.67),
            leg("e", "NYK", "ast", p=.66), leg("f", "MIA", p=.65), leg("a", "BOS", "reb", p=.64)]
    s = A.auto_slip(legs)
    ids = [x["player_key"] for x in s]
    assert len(s) == 5 and "b" not in ids             # no two teammates' points overs
    assert len(set(ids)) == 5                         # one per player
    one_team = [leg(c, "BOS", "reb") for c in "abcdef"]
    assert A.auto_slip(one_team) == []                # needs 2+ teams


def test_slip_needs_new_leg_and_four_different():
    morning = frozenset({"1", "2", "3", "4", "5"})
    assert not A.slip_is_new(frozenset({"1", "2", "3", "4", "9"}), {"9"}, [morning])        # only 1 different
    assert not A.slip_is_new(frozenset({"1", "6", "7", "8", "9"}), set(), [morning])        # no new leg
    assert A.slip_is_new(frozenset({"1", "6", "7", "8", "9"}), {"9"}, [morning])            # 4 different + a new leg


def test_flex_and_kelly():
    d = A.flex5_dist([0.6] * 5)
    ev = sum(p * m for p, m in d) - 1
    assert 0.3 < ev < 0.45 and abs(sum(p for p, _ in d) - 1) < 1e-9
    assert 0 < A.kelly(d) < 0.5
    assert A.kelly(A.flex5_dist([0.5] * 5)) == 0.0


def test_pp_p_and_american():
    assert abs(A.pp_p({"model_side": "under", "model_p_over": 0.4, "model_p_under": 0.55, "model_p_push": 0.05}) - 0.55 / 0.95) < 1e-9
    assert A.american(0.6) == "-150" and A.american(0.4) == "+150"


def test_morning_summary_message():
    t, b = A.morning_sb_message([
        {"player_name": "A", "model_side": "over", "flag_line": 6.5, "market": "ast", "book": "fanduel", "flag_price": -110,
         "ev": 0.05, "best_play": True, "tip_utc": "2026-12-06T00:00:00Z"},
        {"player_name": "B", "model_side": "under", "flag_line": 20.5, "market": "pts", "book": "draftkings", "flag_price": 105,
         "ev": 0.04, "best_play": False, "tip_utc": "2026-12-06T00:00:00Z"}])
    assert t == "10 AM board: 2 sportsbook picks"
    assert b.splitlines()[0].startswith("★ A Over 6.5 AST · FanDuel -110 · EV +5.0%") and "B Under 20.5 PTS · DraftKings +105" in b
    assert A.morning_sb_message([])[0] == "10 AM board: no sportsbook picks today"


def test_stale_offer_is_not_live():
    from nbaprops.lines import live_key
    feed = {"game_id": "401909453", "book": "fanduel", "market": "pr", "player_key": "1631321", "line": 12.5}
    live = {live_key(feed)}
    fd_pra = {"game_id": "401909453", "book": "fanduel", "market": "pra", "player_key": "1631321", "line": 12.5}
    assert not A.is_live(fd_pra, live, {"401909453"})        # FanDuel PRA not in this pull: stale stored row
    assert A.is_live({**fd_pra, "market": "pr"}, live, {"401909453"})
    assert not A.is_live({**fd_pra, "market": "pr", "line": 10.5}, live, {"401909453"})   # moved line
    assert not A.is_live({**fd_pra, "market": "pr"}, live, set())                          # game not pulled
    assert A.is_live(fd_pra, None, None)                                                   # no feed context
