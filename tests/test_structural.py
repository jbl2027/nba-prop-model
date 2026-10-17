"""Structural baseline: shrinkage formula by hand, and the spec 8.1 leakage test (perturb future → unchanged)."""
import numpy as np
import pandas as pd
import pytest

from nbaprops import structural as st

COMP = ["fg2m", "fg2a", "fg3m", "fg3a", "ftm", "fta", "oreb", "dreb", "ast", "stl", "blk", "tov", "pf"]
KMIN = {c: 10.0 for c in st.COUNTS}
RMIN = {b: 12.0 for b in st.DRAFT_BUCKETS}


def synth(n_dates=60, n_players=12, seed=0):
    rng = np.random.default_rng(seed)
    dates = pd.date_range("2024-03-01", periods=n_dates, freq="D")
    games, pgs = [], []
    for i, d in enumerate(dates):
        season = "2023-24" if i < n_dates // 2 else "2024-25"
        gid = f"g{i}"
        games.append({"game_id": gid, "season": season, "season_type": "regular", "home": "AAA", "away": "BBB", "game_date": d.strftime("%Y-%m-%d"),
                      "tip_utc": (d + pd.Timedelta(hours=23)).tz_localize("UTC")})
        for p in range(n_players):
            dnp = rng.random() < 0.15
            row = {"game_id": gid, "espn_player_id": str(100 + p), "nba_player_id": p + 1, "player_name": f"P{p}",
                   "team": "AAA" if p < n_players // 2 else "BBB", "did_not_play": dnp, "dq_flag": False,
                   "min": np.nan if dnp else float(rng.integers(5, 40))}
            for c in COMP:
                row[c] = np.nan if dnp else float(rng.integers(0, 8))
            row["pts"] = np.nan if dnp else 2 * row["fg2m"] + 3 * row["fg3m"] + row["ftm"]
            pgs.append(row)
    players = pd.DataFrame({"nba_player_id": range(1, n_players + 1), "espn_player_id": [str(100 + p) for p in range(n_players)],
                            "position": ["G", "F", "C"] * (n_players // 3),
                            "draft_year": 2020, "draft_round": 1, "draft_number": 5})
    pg = pd.DataFrame(pgs)
    pg["nba_player_id"] = pg["nba_player_id"].astype("Int64")
    return pg, pd.DataFrame(games), players


def run(pg, games, players):
    df = st.prepare(pg, games, players)
    proj = st.project(df, KMIN, RMIN).set_index(["game_id", "player_key"]).sort_index()
    naive = st.naive_baselines(df).set_index(["game_id", "player_key"]).sort_index()
    return proj, naive


def test_shrinkage_formula_by_hand():
    pg, games, players = synth(n_dates=3, n_players=3)
    games["season"] = "2024-25"
    pg["did_not_play"] = False
    pg["min"] = [20.0, 30, 10, 30.0, 10, 20, 25.0, 25, 25]   # game-major: g0 p1..p3, g1 ..., g2 ...
    pg["ast"] = [4.0, 6, 1, 2.0, 3, 0, 5.0, 5, 5]
    proj, _ = run(pg, games, players)
    # player 1 (G), game g2: history g1 (games_ago 0, w=1), g0 (games_ago 1, w=0.5^(1/24))
    w = 0.5 ** (1 / st.COUNTS["ast"][2])
    prior = (4 + 2) / (20 + 30)                          # G pool before g2's date; player 1 is the only G
    rate = (2 + w * 4 + KMIN["ast"] * prior) / (30 + w * 20 + KMIN["ast"])
    wm = 0.5 ** (1 / st.MIN_HALF_LIFE)
    mins = (30 + wm * 20) / (1 + wm)
    r = proj.loc[("g2", "1")]
    assert r["proj_min"] == pytest.approx(mins)
    assert r["proj_ast"] == pytest.approx(mins * rate)
    assert r["n_hist"] == 2


def test_season_pull_toward_prior():
    pg, games, players = synth()
    df = st.prepare(pg, games, players)
    proj = st.project(df, KMIN, RMIN)
    no_pull = st.SEASON_PULL
    try:
        st.SEASON_PULL = 0.0
        proj0 = st.project(df, KMIN, RMIN)
    finally:
        st.SEASON_PULL = no_pull
    first_new = proj["season"].eq("2024-25") & ~proj.duplicated(["player_key", "season"])
    later_old = proj["season"].eq("2023-24")
    assert np.allclose(proj.loc[later_old, "proj_ast"], proj0.loc[later_old, "proj_ast"], equal_nan=True)
    assert not np.allclose(proj.loc[first_new, "proj_ast"], proj0.loc[first_new, "proj_ast"])


@pytest.mark.parametrize("cut", [5, 29, 30, 45])
def test_perturb_future_leaves_past_unchanged(cut):
    """Spec 8.1: rewrite results on and after one date; nothing projected for that date or earlier may change."""
    pg, games, players = synth()
    base_proj, base_naive = run(pg, games, players)

    rng = np.random.default_rng(99)
    cut_date = games["game_date"].iloc[cut]
    fut = pg["game_id"].isin(games.loc[games["game_date"] >= cut_date, "game_id"])
    pg2 = pg.copy()
    for c in COMP + ["min"]:
        pg2.loc[fut, c] = rng.integers(0, 45, fut.sum()).astype(float)
    pg2.loc[fut, "did_not_play"] = rng.random(fut.sum()) < 0.5        # availability changes too
    pg2["pts"] = 2 * pg2["fg2m"] + 3 * pg2["fg3m"] + pg2["ftm"]
    proj, naive = run(pg2, games, players)

    past = games.loc[games["game_date"] <= cut_date, "game_id"]
    cols = [c for c in proj.columns if c.startswith("proj_")] + ["n_hist"]
    a = base_proj.loc[base_proj.index.get_level_values(0).isin(past), cols]
    b = proj.loc[a.index, cols]
    pd.testing.assert_frame_equal(a, b)
    common = base_naive.index.intersection(naive.index)
    na = base_naive.loc[common][base_naive.loc[common].index.get_level_values(0).isin(past)]
    pd.testing.assert_frame_equal(na, naive.loc[na.index])
    # sanity: the perturbation did reach later projections
    later = base_proj.index.get_level_values(0).isin(games.loc[games["game_date"] > cut_date, "game_id"])
    assert not np.allclose(base_proj.loc[later, "proj_pts"], proj.loc[base_proj.index[later], "proj_pts"])


def test_team_change_rule_and_confidence():
    pg, games, players = synth(n_dates=40, n_players=3)
    games["season"] = "2024-25"
    pg["did_not_play"], pg["min"] = False, 30.0
    later = pg["game_id"].isin([f"g{i}" for i in range(20, 40)]) & (pg["nba_player_id"] == 1)
    pg.loc[later, "team"] = "BBB"                       # player 1 is traded after 20 games
    df = st.prepare(pg, games, players)
    on = st.project(df, KMIN, RMIN).set_index(["game_id", "player_key"])
    off = st.project(df, KMIN, RMIN, team_change_rule=False).set_index(["game_id", "player_key"])
    r = on.loc[("g20", "1")]
    assert r["team_changer"] and r["tc_games"] == 0 and r["prev_team"] == "AAA"
    assert r["confidence"] == "low" and "team change" in r["confidence_reason"]
    assert on.loc[("g25", "1"), "confidence"] == "medium"          # games 6-15 with the new team
    assert not on.loc[("g35", "1"), "team_changer"]                 # rule ends after 15 games
    assert on.loc[("g19", "1"), "confidence"] == "normal"
    assert on.loc[("g20", "1"), "proj_ast"] != off.loc[("g20", "1"), "proj_ast"]   # halved padding
    assert on.loc[("g1", "1"), "confidence"] == "low"               # < 10 career games


def test_return_from_absence_and_rookie_prior():
    pg, games, players = synth(n_dates=40, n_players=3)
    games["season"] = "2024-25"
    pg["did_not_play"], pg["min"] = False, 30.0
    gone = pg["game_id"].isin([f"g{i}" for i in range(15, 27)]) & (pg["nba_player_id"] == 2)
    pg.loc[gone, "did_not_play"] = True                 # player 2 misses 12 games
    df = st.prepare(pg, games, players)
    p = st.project(df, KMIN, {**RMIN, "lottery": 25.0}).set_index(["game_id", "player_key"])
    assert p.loc[("g27", "2"), "games_missed"] == 12
    assert [p.loc[(f"g{i}", "2"), "games_since_return"] for i in (27, 28, 29, 30)] == [0, 1, 2, 3]
    assert p.loc[("g29", "2"), "confidence"] == "low" and p.loc[("g30", "2"), "confidence"] == "normal"
    assert p.loc[("g0", "1"), "proj_min"] == 25.0       # no history: draft-bucket minutes prior (pick 5)


def test_offseason_minutes_carryover():
    pg, games, players = synth(n_dates=40, n_players=3)
    pg["did_not_play"] = False
    pg["min"] = 30.0
    pg.loc[pg["game_id"].isin(["g17", "g18", "g19"]), "min"] = 5.0   # end-of-season rest games
    df = st.prepare(pg, games, players)
    p = st.project(df, KMIN, RMIN).set_index(["game_id", "player_key"])
    first = p.loc[("g20", "1"), "proj_min"]          # season 2024-25 starts at g20
    assert p.loc[("g20", "1"), "season"] == "2024-25"
    mins = np.array([30.0] * 17 + [5.0] * 3)
    w = 0.5 ** (np.arange(19, -1, -1) / st.MIN_CARRY_HALF_LIFE)
    assert first == pytest.approx(st.MIN_CARRY_SCALE * (w * mins).sum() / w.sum())
    assert p.loc[("g19", "1"), "proj_min"] < 20      # in season, the 2-game memory follows the rest games
