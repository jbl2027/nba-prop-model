"""Player and game ID crosswalk between nba_api (stats.nba.com, historical) and ESPN (daily live source).

Games: matched on (ET tip date, home tricode, away tricode).
Players: matched inside each (game, team) box score, first by normalized name, then by a unique
stat line (PTS, OREB, DREB, AST, STL, BLK, TOV, FGA, FTA, FG3A). Votes are aggregated across games;
the majority ESPN id wins and disagreements are reported. Players with no shared games (rookies,
players who did not play in the season) are matched to current ESPN rosters by name (team first).
Nothing is dropped silently: every unmapped player or game is returned in `unmapped`.
"""
from __future__ import annotations

import collections
import re
import unicodedata

import pandas as pd

_SUFFIXES = {"jr", "sr", "ii", "iii", "iv", "v"}
STAT_KEY = ("pts", "oreb", "dreb", "ast", "stl", "blk", "tov", "fga", "fta", "fg3a")


def norm_name(name: str) -> str:
    s = unicodedata.normalize("NFKD", name).encode("ascii", "ignore").decode().lower()
    s = re.sub(r"[.'`’,]", "", s).replace("-", " ")
    toks = [t for t in s.split() if t not in _SUFFIXES]
    return " ".join(toks)


def match_games(nba_games: pd.DataFrame, espn_games: pd.DataFrame) -> tuple[pd.DataFrame, pd.DataFrame, pd.DataFrame]:
    """Both frames carry game_date (ET) and the alphabetically sorted team pair team_a, team_b.

    Pairs are unordered because nba_api lists neutral-site games as "@" for both teams.
    Returns (matched, nba_unmatched, espn_unmatched).
    """
    key = ["game_date", "team_a", "team_b"]
    m = nba_games.merge(espn_games, on=key, how="outer", indicator=True)
    matched = m[m["_merge"] == "both"].drop(columns="_merge")
    dup = matched["nba_game_id"].duplicated(keep=False) | matched["espn_game_id"].duplicated(keep=False)
    if dup.any():
        raise ValueError(f"ambiguous game matches: {matched[dup].to_dict('records')[:5]}")
    return (matched.reset_index(drop=True),
            m[m["_merge"] == "left_only"][nba_games.columns].reset_index(drop=True),
            m[m["_merge"] == "right_only"][espn_games.columns].reset_index(drop=True))


def match_players_in_boxes(nba_box: pd.DataFrame, espn_box: pd.DataFrame) -> tuple[pd.DataFrame, pd.DataFrame]:
    """Both frames: game key (nba_game_id), team, player id, player_name and STAT_KEY columns.

    nba_box has nba_player_id; espn_box has espn_player_id. Only players who played should be passed.
    Returns (votes, unmatched_rows): votes = one row per (nba_player_id, espn_player_id, method).
    """
    votes = []
    unmatched = []
    eg = {k: g for k, g in espn_box.groupby(["nba_game_id", "team"])}
    for k, ng in nba_box.groupby(["nba_game_id", "team"]):
        e = eg.get(k)
        if e is None:
            unmatched.extend(ng.assign(why="no ESPN box for team-game").to_dict("records"))
            continue
        e = e.copy()
        e["_n"] = e["player_name"].map(norm_name)
        used: set[str] = set()
        rest = []
        for r in ng.itertuples(index=False):
            hit = e[(e["_n"] == norm_name(r.player_name)) & ~e["espn_player_id"].isin(used)]
            if len(hit) == 1:
                used.add(hit.iloc[0]["espn_player_id"])
                votes.append((r.nba_player_id, hit.iloc[0]["espn_player_id"], "name"))
            else:
                rest.append(r)
        for r in rest:
            cand = e[~e["espn_player_id"].isin(used)]
            same = (cand[list(STAT_KEY)] == pd.Series({c: getattr(r, c) for c in STAT_KEY})).all(axis=1)
            hit = cand[same]
            if len(hit) == 1:
                used.add(hit.iloc[0]["espn_player_id"])
                votes.append((r.nba_player_id, hit.iloc[0]["espn_player_id"], "statline"))
            else:
                d = r._asdict()
                d["why"] = f"{len(hit)} stat-line candidates"
                unmatched.append(d)
    return (pd.DataFrame(votes, columns=["nba_player_id", "espn_player_id", "method"]),
            pd.DataFrame(unmatched))


def resolve_votes(votes: pd.DataFrame) -> pd.DataFrame:
    """Collapse per-game votes to one ESPN id per nba_player_id (majority), with agreement counts."""
    out = []
    for pid, g in votes.groupby("nba_player_id"):
        c = collections.Counter(g["espn_player_id"])
        (best, n), = c.most_common(1)
        # ESPN occasionally has two athlete records for one person (e.g. a 10-day stint years earlier).
        # Minority ids are kept as aliases so their box rows still map; the majority id is primary.
        out.append({"nba_player_id": pid, "espn_player_id": best, "n_games": n,
                    "n_conflict": len(g) - n, "method": "box:" + "/".join(sorted(set(g["method"]))),
                    "espn_alt_ids": ";".join(sorted(k for k in c if k != best))})
    df = pd.DataFrame(out)
    # One ESPN id must not serve two NBA ids.
    dup = df["espn_player_id"].duplicated(keep=False)
    df["espn_id_shared"] = dup
    return df


def match_to_rosters(players: pd.DataFrame, rosters: pd.DataFrame) -> tuple[pd.DataFrame, pd.DataFrame]:
    """players: nba_player_id, player_name, team.  rosters: espn_player_id, player_name, team.

    Same team + same normalized name first, then a unique normalized name league-wide.
    """
    r = rosters.assign(_n=rosters["player_name"].map(norm_name))
    out, miss = [], []
    for p in players.itertuples(index=False):
        n = norm_name(p.player_name)
        hit = r[(r["_n"] == n) & (r["team"] == p.team)]
        method = "roster:team+name"
        if len(hit) != 1:
            hit = r[r["_n"] == n]
            method = "roster:name"
        if len(hit) == 1:
            out.append({"nba_player_id": p.nba_player_id, "espn_player_id": hit.iloc[0]["espn_player_id"],
                        "n_games": 0, "n_conflict": 0, "method": method, "espn_id_shared": False})
        else:
            miss.append({**p._asdict(), "why": f"{len(hit)} roster name candidates"})
    return pd.DataFrame(out), pd.DataFrame(miss)


def match_by_search(players: pd.DataFrame, search) -> tuple[pd.DataFrame, pd.DataFrame]:
    """Last resort: ESPN athlete search. Accept only a single same-name result, preferring the NBA league
    over summer leagues (method "search:summer-league" is lower confidence; recheck when they play)."""
    out, miss = [], []
    for p in players.itertuples(index=False):
        same = [h for h in search(p.player_name) if norm_name(h.get("displayName", "")) == norm_name(p.player_name)]
        nba = [h for h in same if h.get("_league") == "nba"]
        hits, method = (nba, "search:name") if nba else (same, "search:summer-league")
        if len(hits) == 1:
            out.append({"nba_player_id": p.nba_player_id, "espn_player_id": str(hits[0]["id"]),
                        "n_games": 0, "n_conflict": 0, "method": method, "espn_id_shared": False})
        else:
            miss.append({**p._asdict(), "why": f"{len(hits)} ESPN search matches"})
    return pd.DataFrame(out), pd.DataFrame(miss)
