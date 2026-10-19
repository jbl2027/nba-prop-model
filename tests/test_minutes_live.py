"""Milestone 6 serving: artifact versions (publish, champion, rollback, keep 3) and train/serve parity of the
schedule-only rest features against the backfill's team_context."""
from pathlib import Path

import pandas as pd
import pytest

from nbaprops import artifacts
from nbaprops import minutes as mn

ROOT = Path(__file__).resolve().parents[1]


def test_publish_load_rollback_keeps_last_three(tmp_path):
    s = artifacts.LocalArtifacts(tmp_path)
    for v in ("v1", "v2", "v3", "v4"):
        artifacts.publish(s, "minutes", {"q50.txt": v.encode()}, {"rounds": 1}, version=v)
    p = artifacts.pointer(s, "minutes")
    assert p["champion"] == "v4" and p["history"] == ["v4", "v3", "v2"]
    files, meta = artifacts.load(s, "minutes", ["q50.txt"])
    assert files["q50.txt"] == b"v4" and meta["version"] == "v4"
    assert artifacts.rollback(s, "minutes") == "v3"
    assert artifacts.load(s, "minutes", ["q50.txt"])[0]["q50.txt"] == b"v3"


@pytest.mark.skipif(not (ROOT / "data/processed/2024-25/team_context.parquet").exists(), reason="needs local backfill")
def test_schedule_rest_matches_team_context():
    g = pd.read_parquet(ROOT / "data/processed/2024-25/games.parquet")
    g = g[g["season_type"].isin(("regular", "playin", "playoffs"))]
    ctx = pd.read_parquet(ROOT / "data/processed/2024-25/team_context.parquet")
    live = mn.schedule_rest(g)
    m = ctx.merge(live, on=["game_id", "team"], suffixes=("", "_live"))
    assert len(m) == len(ctx)
    assert (m["games_last_7d"] == m["games_last_7d_live"]).all()
    assert (m["b2b"].astype(bool) == m["b2b_live"].astype(bool)).all()
    both = m["days_rest"].notna()
    assert (m.loc[both, "days_rest"] == m.loc[both, "days_rest_live"]).all() and m["days_rest_live"][~both].isna().all()
