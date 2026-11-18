"""Edge rule v2 launch (2026-11-18): posts and cards cite the live best-play record once it exists, else the backtest,
always labelled as a backtest."""
from nbaprops.content import captions, cards, social

SEASON = {"period": "season", "from_date": "2026-11-08", "to_date": "2026-11-19", "picks": 100, "wins": 60, "losses": 40,
          "pushes": 0, "units": 12.3, "roi": 0.12, "clv_beat": 0.6, "hit_rate": 0.6}
BT = {**SEASON, "period": "model_backtest", "to_date": "2026-11-18", "picks": 90, "wins": 55, "losses": 35}
LIVE0 = {**SEASON, "period": "model_live", "from_date": "2026-11-19", "picks": 0, "wins": 0, "losses": 0, "units": 0}
LIVE = {**LIVE0, "picks": 10, "wins": 6, "losses": 4, "units": 1.5}


def test_backtest_until_live_has_picks():
    r = captions.marketing_record([SEASON, BT, LIVE0])
    assert r["kind"] == "backtest" and r["live_start"] == "Nov 19"
    f = captions.props_footer(r)
    assert "backtest" in f and "**55-35**" in f and "Nov 8-Nov 18" in f
    assert cards.season_card_spec(r)["title"] == "Upgraded model · backtest"
    assert "backtest" in social.record_line(r)


def test_live_record_once_graded():
    r = captions.marketing_record([SEASON, BT, LIVE])
    assert r["kind"] == "live" and "since our model upgrade on Nov 19" in r["label"]
    f = captions.props_footer(r)
    assert "backtest" not in f and "**6-4**" in f
    assert "best plays" in cards.season_card_spec(r)["note"]


def test_before_the_upgrade_season_row():
    r = captions.marketing_record([SEASON])
    assert r["kind"] == "season" and "This season" in captions.props_footer(r)
