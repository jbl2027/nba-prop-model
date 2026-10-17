"""Build the nba_api <-> ESPN player and game ID crosswalk. Runs LOCALLY (needs stats.nba.com).

    python -m scripts.build_crosswalk [--seasons 2021-22,...,2025-26] [--active-season 2026-27]

Writes (committed, small, read by the cloud pipeline and tests):
    reference/game_xwalk_<season>.csv        nba_game_id <-> espn_game_id
    reference/player_xwalk.csv               nba_player_id <-> espn_player_id (+ method, agreement)
    reference/xwalk_unmapped.csv             everything that did not map, with the reason
    reference/xwalk_inputs/*.csv             the NBA-side universes the test checks coverage against
Raw pulls are cached under data/raw/ (gitignored) with fetch timestamps.
"""
from __future__ import annotations

import argparse
import logging
from pathlib import Path

import pandas as pd
import requests
from nba_api.stats.endpoints import commonallplayers, leaguegamelog

from nbaprops import crosswalk as xw
from nbaprops import rawstore
from nbaprops.reference.teams import NBA_ID_TO_TRICODE, TEAMS
from nbaprops.sources import espn

log = logging.getLogger("crosswalk")
REF = Path(__file__).resolve().parents[1] / "reference"
NBA_SEASON_TYPES = ["Regular Season", "PlayIn", "Playoffs"]
ESPN_SEASON_TYPES = [2, 3, 5]


def _nba_log(season: str, season_type: str, mode: str) -> pd.DataFrame:
    def fetch():
        ep = leaguegamelog.LeagueGameLog(season=season, season_type_all_star=season_type,
                                         player_or_team_abbreviation=mode, timeout=60)
        return ep.get_dict()
    d = rawstore.cached("nba_api/leaguegamelog", f"{season}_{season_type.replace(' ', '')}_{mode}", fetch)
    rs = d["resultSets"][0]
    return pd.DataFrame(rs["rowSet"], columns=rs["headers"]).assign(SEASON_TYPE=season_type)


def nba_games(season: str) -> pd.DataFrame:
    """One row per game. Neutral-site games list both teams with "@", so home/away can be unknown
    here; matching uses the unordered team pair."""
    t = pd.concat([_nba_log(season, st, "T") for st in NBA_SEASON_TYPES], ignore_index=True)
    rows = []
    for gid, g in t.groupby("GAME_ID"):
        if len(g) != 2:
            raise ValueError(f"game {gid} has {len(g)} team rows")
        home = g[g["MATCHUP"].str.contains(" vs. ")]
        a, b = sorted(g["TEAM_ABBREVIATION"])
        rows.append({"nba_game_id": gid, "game_date": g["GAME_DATE"].iloc[0], "team_a": a, "team_b": b,
                     "nba_home": home["TEAM_ABBREVIATION"].iloc[0] if len(home) == 1 else None,
                     "season_type": g["SEASON_TYPE"].iloc[0]})
    return pd.DataFrame(rows)


def nba_player_box(season: str) -> pd.DataFrame:
    p = pd.concat([_nba_log(season, st, "P") for st in NBA_SEASON_TYPES], ignore_index=True)
    return pd.DataFrame({
        "nba_game_id": p["GAME_ID"], "team": p["TEAM_ABBREVIATION"], "nba_player_id": p["PLAYER_ID"],
        "player_name": p["PLAYER_NAME"], "pts": p["PTS"], "oreb": p["OREB"], "dreb": p["DREB"],
        "ast": p["AST"], "stl": p["STL"], "blk": p["BLK"], "tov": p["TOV"], "fga": p["FGA"],
        "fta": p["FTA"], "fg3a": p["FG3A"], "game_date": p["GAME_DATE"],
    })


def nba_active(season: str) -> pd.DataFrame:
    d = rawstore.cached("nba_api/commonallplayers", f"{season}_current", lambda: commonallplayers.CommonAllPlayers(
        is_only_current_season=1, season=season, timeout=60).get_dict())
    rs = d["resultSets"][0]
    a = pd.DataFrame(rs["rowSet"], columns=rs["headers"])
    return pd.DataFrame({"nba_player_id": a["PERSON_ID"], "player_name": a["DISPLAY_FIRST_LAST"],
                         "team": a["TEAM_ID"].map(NBA_ID_TO_TRICODE)})


def espn_games(espn_season: int) -> pd.DataFrame:
    rows = {}
    for tri, (_, espn_id, _, _) in TEAMS.items():
        for st in ESPN_SEASON_TYPES:
            evs = rawstore.cached("espn/team_schedule", f"{espn_season}_{st}_{espn_id}",
                                  lambda: espn.team_schedule(espn_id, espn_season, st))
            for e in evs:
                g = espn.game_row(e)
                if g["home"] and g["away"]:  # skips All-Star style non-franchise games
                    rows[g["espn_game_id"]] = g
    df = pd.DataFrame(rows.values())
    df["game_date"] = df["tip_utc"].map(lambda s: espn.tip_date_et(s).isoformat())
    pair = df[["home", "away"]].apply(sorted, axis=1)
    df["team_a"], df["team_b"] = pair.str[0], pair.str[1]
    return df


def espn_player_box(game_ids: list[str]) -> tuple[pd.DataFrame, list[str]]:
    """Player rows for each game, plus the game ids whose ESPN summary is unavailable (logged, not cached)."""
    rows, missing = [], []
    for i, gid in enumerate(game_ids):
        try:
            summ = rawstore.cached("espn/summary", gid, lambda: espn.summary(gid))
        except requests.HTTPError as e:
            log.warning("ESPN summary unavailable for %s: %s", gid, e)
            missing.append(gid)
            continue
        for r in espn.parse_boxscore(summ):
            r["espn_game_id"] = gid
            rows.append(r)
        if (i + 1) % 100 == 0:
            log.info("ESPN summaries: %d/%d", i + 1, len(game_ids))
    df = pd.DataFrame(rows)
    df["fga"] = df["fg2a"] + df["fg3a"]
    return df, missing


def espn_rosters() -> pd.DataFrame:
    rows = []
    for tri, (_, espn_id, _, _) in TEAMS.items():
        for a in espn.team_roster(espn_id):  # current rosters: not cached, always fresh
            rows.append({"espn_player_id": a["id"], "player_name": a["displayName"], "team": tri})
    return pd.DataFrame(rows)


def season_games_and_votes(season: str):
    """Match one season's games, then collect player votes from the shared box scores."""
    espn_season = int(season[:4]) + 1
    tag = season.replace("-", "_")
    ng = nba_games(season)
    eg = espn_games(espn_season)
    eg_done = eg[eg["completed"]]
    matched, nba_un, espn_un = xw.match_games(ng, eg_done[["espn_game_id", "game_date", "team_a", "team_b", "home", "away"]])
    log.info("%s games: nba=%d espn(final)=%d matched=%d nba_unmatched=%d espn_only=%d",
             season, len(ng), len(eg_done), len(matched), len(nba_un), len(espn_un))
    ng.to_csv(REF / "xwalk_inputs" / f"nba_games_{tag}.csv", index=False)
    matched.to_csv(REF / f"game_xwalk_{tag}.csv", index=False)

    nb = nba_player_box(season)
    eb, no_summary = espn_player_box(matched["espn_game_id"].tolist())
    eb = eb[~eb["did_not_play"] & eb["espn_player_id"].notna()].merge(matched[["nba_game_id", "espn_game_id"]], on="espn_game_id")
    votes, box_un = xw.match_players_in_boxes(nb, eb)
    un = [{"kind": "game", "id": r.nba_game_id, "name": f"{r.team_a}-{r.team_b} {r.game_date}", "why": "no ESPN final"}
          for r in nba_un.itertuples()]
    un += [{"kind": "game_no_espn_box", "id": g, "name": season, "why": "ESPN summary 404; box players not cross-checked"}
           for g in no_summary]
    un += [{"kind": "game_espn_only", "id": r.espn_game_id, "name": f"{r.away}@{r.home} {r.game_date}",
            "why": "no nba_api game (e.g. NBA Cup final is not in the stats game log)"} for r in espn_un.itertuples()]
    un += [{"kind": "player_box_row", "id": r["nba_player_id"], "name": r["player_name"],
            "why": f"{r['nba_game_id']} {r['team']}: {r['why']}"} for r in box_un.to_dict("records")]
    played = nb.assign(season=season)[["nba_player_id", "player_name", "team", "game_date", "season"]]
    summary = dict(season=season, nba=len(ng), matched=len(matched), unmatched=len(nba_un), espn_only=len(espn_un),
                   no_box=len(no_summary), box_unmatched=len(box_un))
    return votes, played, un, summary


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--seasons", default="2021-22,2022-23,2023-24,2024-25,2025-26")
    ap.add_argument("--active-season", default="2026-27")
    args = ap.parse_args()
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")
    (REF / "xwalk_inputs").mkdir(parents=True, exist_ok=True)

    votes, played, un, summaries = [], [], [], []
    for season in args.seasons.split(","):
        v, p, u, s = season_games_and_votes(season)
        votes.append(v), played.append(p), summaries.append(s)
        un += u
    mapped = xw.resolve_votes(pd.concat(votes, ignore_index=True))

    # ---- universe: everyone who played in any backfill season + everyone active now ----
    nb = pd.concat(played, ignore_index=True)
    last = nb.sort_values("game_date").groupby("nba_player_id").agg(
        player_name=("player_name", "last"), team=("team", "last"),
        seasons=("season", lambda s: "+".join(sorted(set(s))))).reset_index()
    seasons_by_player = last.set_index("nba_player_id")["seasons"]
    active = nba_active(args.active_season)
    universe = pd.concat([last.drop(columns="seasons").assign(src="played"),
                          active.assign(src=f"active_{args.active_season}")])
    universe = universe.groupby("nba_player_id").agg(
        player_name=("player_name", "last"), team=("team", "last"),
        src=("src", lambda s: "+".join(sorted(set(s))))).reset_index()
    universe["seasons"] = universe["nba_player_id"].map(seasons_by_player).fillna("")
    universe.to_csv(REF / "xwalk_inputs" / "player_universe.csv", index=False)

    rest = universe[~universe["nba_player_id"].isin(mapped["nba_player_id"])]
    roster_map, roster_un = xw.match_to_rosters(rest[["nba_player_id", "player_name", "team"]], espn_rosters())
    search_map, roster_un = (xw.match_by_search(roster_un[["nba_player_id", "player_name", "team"]],
                                                espn.search_players)
                             if len(roster_un) else (pd.DataFrame(), roster_un))
    allmap = pd.concat([mapped, roster_map, search_map], ignore_index=True)
    allmap["espn_alt_ids"] = allmap["espn_alt_ids"].fillna("")
    every = pd.concat([allmap["espn_player_id"],
                       allmap["espn_alt_ids"].str.split(";").explode().loc[lambda x: x != ""]])
    shared = set(every[every.duplicated()])
    allmap["espn_id_shared"] = allmap["espn_player_id"].isin(shared) | allmap["espn_alt_ids"].map(
        lambda a: any(x in shared for x in a.split(";") if x))
    names = universe.set_index("nba_player_id")["player_name"]
    allmap.insert(1, "nba_name", allmap["nba_player_id"].map(names))
    allmap.sort_values("nba_name").to_csv(REF / "player_xwalk.csv", index=False)

    # ---- unmapped log: nothing dropped silently ----
    un += [{"kind": "player", "id": r.nba_player_id, "name": r.player_name, "why": r.why}
           for r in roster_un.itertuples()] if len(roster_un) else []
    un += [{"kind": "player_conflict", "id": r.nba_player_id, "name": r.nba_name,
            "why": f"{r.n_conflict} game(s) under ESPN id(s) {r.espn_alt_ids}: kept as alias (duplicate ESPN record)"}
           for r in allmap.itertuples() if r.n_conflict]
    un += [{"kind": "espn_id_shared", "id": r.nba_player_id, "name": r.nba_name, "why": f"espn {r.espn_player_id}"}
           for r in allmap.itertuples() if r.espn_id_shared]
    pd.DataFrame(un, columns=["kind", "id", "name", "why"]).to_csv(REF / "xwalk_unmapped.csv", index=False)

    print("\n=== Crosswalk summary ===")
    print(pd.DataFrame(summaries).to_string(index=False))
    print(f"players universe={len(universe)}  mapped={allmap['nba_player_id'].nunique()}  "
          f"unmapped={len(roster_un)}")
    print(allmap["method"].value_counts().to_string())
    print(f"conflicts={int((allmap['n_conflict'] > 0).sum())}  shared espn ids={int(allmap['espn_id_shared'].sum())}")
    act = universe[universe["src"].str.contains("active")]
    print(f"active {args.active_season}: {len(act)}  mapped={act['nba_player_id'].isin(allmap['nba_player_id']).sum()}")


if __name__ == "__main__":
    main()
