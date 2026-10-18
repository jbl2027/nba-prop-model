"""Opening-night stopgaps: appearance-share P(play) windows (in season, carryover, trades, no history,
point-in-time) and the 240-minute team scaling helper."""
import numpy as np
import pandas as pd
import pytest

from nbaprops import availability as av
from nbaprops import structural as st

COMP = ["fg2m", "fg2a", "fg3m", "fg3a", "ftm", "fta", "oreb", "dreb", "ast", "stl", "blk", "tov", "pf", "pts"]
PRIOR = {b: 0.3 for b in st.DRAFT_BUCKETS}


def games(n1=20, n2=5):
    """AAA vs BBB every day: n1 games in 2024-25, then n2 in 2025-26."""
    rows = []
    for i in range(n1 + n2):
        d = pd.Timestamp("2025-01-01") + pd.Timedelta(days=i if i < n1 else i + 200)
        rows.append({"game_id": f"g{i}", "season": "2024-25" if i < n1 else "2025-26", "season_type": "regular",
                     "game_date": d.strftime("%Y-%m-%d"), "tip_utc": (d + pd.Timedelta(hours=23)).tz_localize("UTC"),
                     "home": "AAA", "away": "BBB"})
    return pd.DataFrame(rows)


def row(gid, team, played=True, pid=1, target=False):
    r = {"game_id": gid, "espn_player_id": str(100 + pid), "nba_player_id": pid, "player_name": f"P{pid}",
         "team": team, "did_not_play": not played, "dq_flag": False, "min": 20.0 if played else np.nan,
         "is_target": target}
    r.update({c: 0.0 for c in COMP})
    return r


def share(rows, g, **kw):
    pg = pd.DataFrame(rows)
    pg["nba_player_id"] = pg["nba_player_id"].astype("Int64")
    players = pd.DataFrame({"nba_player_id": [1, 2], "espn_player_id": ["101", "102"], "position": "G",
                            "draft_year": 2020, "draft_round": 1, "draft_number": 5})
    df = st.prepare(pg, g, players)
    return df.join(av.appearance_share(df, g, PRIOR, **kw)).set_index(["game_id", "player_key"])


def test_in_season_window_active_games_vs_team_games():
    g = games()
    # listed g0..g9 (played in g0-g4, DNP g5-g9), not listed g10..g14 (inactive), played g15..g18
    rows = [row(f"g{i}", "AAA", played=i < 5) for i in range(10)] + [row(f"g{i}", "AAA") for i in range(15, 19)]
    rows.append(row("g19", "AAA", played=False, target=True))
    r = share(rows, g).loc[("g19", "1")]                        # default: last 10 active games g4..g18
    assert r["app_slots"] == 10 and r["app_n"] == 5 and r["app_share"] == pytest.approx(0.5)
    r = share(rows, g, denominator="team").loc[("g19", "1")]    # team games g9..g18, unlisted = miss
    assert r["app_slots"] == 10 and r["app_n"] == 4 and r["app_share"] == pytest.approx(0.4)


def test_point_in_time_future_changes_nothing():
    g = games()
    base = [row(f"g{i}", "AAA", played=i % 3 > 0) for i in range(12)]
    a = share(base + [row(f"g{i}", "AAA") for i in range(12, 20)], g)
    b = share(base + [row(f"g{i}", "AAA", played=False) for i in range(12, 20)], g)
    assert a.loc[("g12", "1"), "app_share"] == b.loc[("g12", "1"), "app_share"]


def test_opening_night_carryover_uses_last_season_rate():
    g = games()
    rows = [row(f"g{i}", "AAA", played=i >= 15) for i in range(20)]       # last season: played 5 of 20
    s = share(rows + [row("g20", "AAA", played=False, target=True)], g, carry_slots=20)
    assert s.loc[("g20", "1"), "app_share"] == pytest.approx(5 / 20)
    s10 = share(rows + [row("g20", "AAA", played=False, target=True)], g, carry_slots=None)
    assert s10.loc[("g20", "1"), "app_share"] == pytest.approx(5 / 10)      # last 10 slots one for one


def test_traded_player_window_ends_at_last_listing_with_old_team():
    g = games()
    rows = [row(f"g{i}", "AAA") for i in range(10)]                       # played g0-g9 for AAA, then traded
    s = share(rows + [row("g19", "BBB", played=False, target=True)], g, carry_slots=None, denominator="team")
    r = s.loc[("g19", "1")]
    assert r["app_n"] == 10 and r["app_share"] == pytest.approx(1.0)       # AAA's g10-g18 not counted


def test_no_history_gets_prior():
    g = games()
    s = share([row("g0", "AAA", pid=1), row("g3", "AAA", pid=2, target=True)], g)
    assert s.loc[("g3", "2"), "app_slots"] == 0 and s.loc[("g3", "2"), "app_share"] == pytest.approx(0.3)


def test_scale_team_minutes_hits_target_and_scales_counts():
    p = pd.DataFrame({"game_id": "g", "team": ["A"] * 3, "p_play": [1.0, 1.0, 0.5], "proj_min": [40.0, 30.0, 20.0],
                      "proj_pts": [20.0, 10.0, 6.0], "proj_fg3_pct": 0.36})
    q = av.scale_team_minutes(p, target=60.0)
    assert (q["p_play"] * q["proj_min"]).sum() == pytest.approx(60.0)
    assert (q["proj_pts"] / q["proj_min"]).tolist() == pytest.approx((p["proj_pts"] / p["proj_min"]).tolist())
    assert (q["proj_fg3_pct"] == 0.36).all()


def test_scale_bench_keeps_28_plus_fixed_and_caps_at_high():
    p = pd.DataFrame({"game_id": "g", "team": "A", "p_play": 1.0, "proj_min": [36.0, 30.0, 20.0, 10.0],
                      "min_high": [40.0, 38.0, 22.0, 30.0], "proj_pts": [20.0, 15.0, 8.0, 4.0]})
    down = av.scale_bench(p, target=86.0)              # 66 fixed -> others 30 -> 20
    assert down["proj_min"].tolist()[:2] == [36.0, 30.0] and down["proj_min"].sum() == pytest.approx(86.0)
    assert down["proj_min"].iloc[2] == pytest.approx(20 * 20 / 30)
    up = av.scale_bench(p, target=120.0)               # others need 54: 20 caps at 22, 10 -> 32? cap 30
    assert up["proj_min"].iloc[2] == pytest.approx(22.0) and up["proj_min"].iloc[3] == pytest.approx(30.0)
    assert up["proj_pts"].iloc[3] == pytest.approx(12.0)


def test_scale_bench_down_only_leaves_short_teams_alone():
    p = pd.DataFrame({"game_id": ["g"] * 2 + ["h"] * 2, "team": "A", "p_play": 1.0, "proj_min": [30.0, 20.0] * 2,
                      "min_high": 40.0, "proj_pts": 10.0})
    q = av.scale_bench(p, target=40.0, up=False)          # over: 20 -> 10 (both games are 50 > 40)
    assert q["proj_min"].tolist() == pytest.approx([30.0, 10.0, 30.0, 10.0])
    r = av.scale_bench(p, target=80.0, up=False)          # under: unchanged
    assert r["proj_min"].tolist() == pytest.approx([30.0, 20.0, 30.0, 20.0])
