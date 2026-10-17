"""Crosswalk coverage: every backfill-season nba_api game and every player in the universe (played in any
backfill season or active in 2026-27) must map to an ESPN id. Built by `python -m scripts.build_crosswalk`."""
from pathlib import Path

import pandas as pd
import pytest

from nbaprops.crosswalk import match_players_in_boxes, norm_name, resolve_votes

REF = Path(__file__).resolve().parents[1] / "reference"
needs_ref = pytest.mark.skipif(not (REF / "player_xwalk.csv").exists(), reason="crosswalk not built")


def test_norm_name():
    assert norm_name("Nikola Jokić") == norm_name("Nikola Jokic")
    assert norm_name("Walter Clayton Jr.") == "walter clayton"
    assert norm_name("Shai Gilgeous-Alexander") == "shai gilgeous alexander"
    assert norm_name("De'Aaron Fox") == "deaaron fox"


def test_statline_fallback_and_votes():
    stats = dict(pts=10, oreb=1, dreb=2, ast=3, stl=0, blk=0, tov=1, fga=8, fta=2, fg3a=3)
    nba = pd.DataFrame([dict(nba_game_id="g1", team="NOP", nba_player_id=1, player_name="Herb Jones", **stats)])
    esp = pd.DataFrame([dict(nba_game_id="g1", team="NOP", espn_player_id="e9", player_name="Herbert Jones", **stats),
                        dict(nba_game_id="g1", team="NOP", espn_player_id="e8", player_name="Other Guy",
                             **{**stats, "pts": 4})])
    votes, un = match_players_in_boxes(nba, esp)
    assert votes.to_dict("records") == [{"nba_player_id": 1, "espn_player_id": "e9", "method": "statline"}]
    assert un.empty
    r = resolve_votes(votes)
    assert r.iloc[0]["n_conflict"] == 0


SEASONS = ["2021_22", "2022_23", "2023_24", "2024_25", "2025_26"]


@needs_ref
@pytest.mark.parametrize("tag", SEASONS)
def test_every_game_maps(tag):
    if not (REF / f"game_xwalk_{tag}.csv").exists():
        pytest.skip(f"{tag} crosswalk not built")
    games = pd.read_csv(REF / "xwalk_inputs" / f"nba_games_{tag}.csv", dtype=str)
    xw = pd.read_csv(REF / f"game_xwalk_{tag}.csv", dtype=str)
    missing = set(games["nba_game_id"]) - set(xw["nba_game_id"])
    assert not missing, f"unmapped {tag} games: {sorted(missing)[:10]}"
    assert xw["espn_game_id"].is_unique


@needs_ref
def test_every_player_who_played_maps():
    uni = pd.read_csv(REF / "xwalk_inputs" / "player_universe.csv")
    xw = pd.read_csv(REF / "player_xwalk.csv", dtype={"espn_player_id": str})
    played = uni[uni["src"].str.contains("played")]
    missing = played[~played["nba_player_id"].isin(xw["nba_player_id"])]
    assert missing.empty, "unmapped players who played:\n" + missing.to_string()
    assert xw["nba_player_id"].is_unique
    assert not xw["espn_id_shared"].any(), xw[xw["espn_id_shared"]].to_string()


@needs_ref
def test_every_active_player_maps_or_is_logged():
    """Active (2026-27) players must map. The only allowed exception is a player ESPN has no NBA or
    summer-league record for at all; those must be listed in xwalk_unmapped.csv (never silently dropped)."""
    uni = pd.read_csv(REF / "xwalk_inputs" / "player_universe.csv")
    xw = pd.read_csv(REF / "player_xwalk.csv")
    un = pd.read_csv(REF / "xwalk_unmapped.csv")
    logged = set(un.loc[(un["kind"] == "player") & un["why"].str.contains("0 ESPN search matches"), "id"])
    active = uni[uni["src"].str.contains("active")]
    missing = active[~active["nba_player_id"].isin(xw["nba_player_id"])]
    not_logged = missing[~missing["nba_player_id"].isin(logged)]
    assert not_logged.empty, "active players neither mapped nor logged:\n" + not_logged.to_string()
    assert len(missing) <= 5, f"too many active players without an ESPN record: {missing['player_name'].tolist()}"
