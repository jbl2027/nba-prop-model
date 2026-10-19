"""Milestone 7 redistribution features on a toy team: an out star's usage goes to active teammates in proportion
to usage^1.5 x minutes, a big's rebounds mostly to the other big, and nobody counts his own absence."""
import pandas as pd

from nbaprops import rates as rt


def test_redistribution_toy_team():
    tip0, tip1 = pd.Timestamp("2025-01-01T00:00Z"), pd.Timestamp("2025-01-03T00:00Z")
    players = [("star", "G", 0.6, 0.30, 0.10), ("wing", "F", 0.3, 0.10, 0.15), ("big1", "C", 0.2, 0.05, 0.40),
               ("big2", "C", 0.2, 0.05, 0.40)]
    rows = []
    for g, tip in (("g0", tip0), ("g1", tip1)):
        for k, pos, u, a, r in players:
            rows.append({"game_id": g, "team": "AAA", "tip_utc": tip, "player_key": k, "listed": True, "pos_group": pos,
                         "dm5": 30.0, "min": 30.0, "r_usg": u, "r_ast": a, "r_reb": r,
                         "status": ("Out" if g == "g1" and k in ("star", "big1") else None)})
    f = rt.redistribution(pd.DataFrame(rows))
    f = f[f["game_id"] == "g1"].set_index("player_key")
    assert f.loc["wing", "usage_gain"] > f.loc["big2", "usage_gain"] > 0          # higher usage absorbs more
    assert f.loc["star", "usage_gain"] == 0                                        # out players gain nothing
    assert f.loc["big2", "reb_gain"] > f.loc["wing", "reb_gain"] > 0               # 2/3 to the remaining big
    assert f.loc["star", "out_usage_sum"] < f.loc["wing", "out_usage_sum"]         # own absence excluded
    assert f.loc["wing", "top_usage_out"] == 1 and f.loc["star", "top_usage_out"] == 0
