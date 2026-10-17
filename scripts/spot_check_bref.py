"""Spot-check processed player-games against Basketball Reference game logs (regular season).

    python -m scripts.spot_check_bref --season 2025-26
BRef pages are cached in the raw store (fetched politely, one page every 4 s).
"""
from __future__ import annotations

import argparse
import io
import time
from pathlib import Path

import pandas as pd
import requests

from nbaprops import rawstore
from nbaprops.http import CHROME_UA

OUT = Path(__file__).resolve().parents[1] / "data" / "processed"
# (name, bref id, nba_player_id). Olbrich is included because ESPN blanked 22 of his games (gate -> cdn).
PLAYERS = [
    ("Nikola Jokic", "jokicni01", 203999),
    ("Shai Gilgeous-Alexander", "gilgesh01", 1628983),
    ("Victor Wembanyama", "wembavi01", 1641705),
    ("Jalen Brunson", "brunsja01", 1628973),
    ("Lachlan Olbrich", "olbrila01", 1642950),
]
# seasons before 2025-26 (Wembanyama/Olbrich not in the league for all of them)
PLAYERS_OLDER = PLAYERS[:2] + [PLAYERS[3], ("LeBron James", "jamesle01", 2544), ("Stephen Curry", "curryst01", 201939)]
STATS = {"MP": "min", "PTS": "pts", "TRB": "reb", "AST": "ast", "3P": "fg3m", "STL": "stl", "BLK": "blk",
         "TOV": "tov", "FGA": "fga", "FTA": "fta"}


def bref_log(bref_id: str, end_year: int) -> pd.DataFrame:
    def fetch():
        time.sleep(4)
        r = requests.get(f"https://www.basketball-reference.com/players/{bref_id[0]}/{bref_id}/gamelog/{end_year}",
                         headers={"User-Agent": CHROME_UA}, timeout=30)
        r.raise_for_status()
        return r.text
    html = rawstore.cached("bref/gamelog", f"{bref_id}_{end_year}", fetch)
    t = pd.read_html(io.StringIO(html), attrs={"id": "player_game_log_reg"})[0]
    t = t[t["MP"].astype(str).str.contains(":")].copy()  # drops header repeats and Inactive/DNP rows
    mp = t["MP"].str.split(":", expand=True).astype(int)
    t["MP"] = (mp[0] + mp[1] / 60).round().astype(int)
    for c in STATS:
        t[c] = pd.to_numeric(t[c])
    return t.rename(columns={"Date": "game_date"})[["game_date", *STATS]]


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--season", default="2025-26")
    args = ap.parse_args()
    d = OUT / args.season
    pg = pd.read_parquet(d / "player_games.parquet")
    g = pd.read_parquet(d / "games.parquet")
    pg = pg[~pg["did_not_play"]].merge(g[["game_id", "game_date", "season_type"]], on="game_id")
    pg = pg[pg["season_type"] == "regular"]
    pg["reb"], pg["fga"] = pg["oreb"] + pg["dreb"], pg["fg2a"] + pg["fg3a"]

    summary = []
    for name, bref_id, pid in (PLAYERS if args.season == "2025-26" else PLAYERS_OLDER):
        b = bref_log(bref_id, int(args.season[:4]) + 1)
        ours = pg[pg["nba_player_id"] == pid][["game_date", "source", "dq_flag", *STATS.values()]]
        j = b.merge(ours, on="game_date", how="outer", indicator=True)
        both = j[j["_merge"] == "both"]
        diffs = {k: int((both[k] != both[v]).sum()) for k, v in STATS.items()}
        summary.append({"player": name, "bref_games": len(b), "our_games": len(ours),
                        "only_bref": int((j["_merge"] == "left_only").sum()),
                        "only_ours": int((j["_merge"] == "right_only").sum()),
                        "games_from_cdn": int((ours["source"] == "cdn").sum()),
                        "stat_cells_differing": sum(v for k, v in diffs.items() if k != "MP"),
                        "min_off_by_1": diffs["MP"],
                        "pts": f"{int(both['PTS'].sum())} / {int(both['pts'].sum())}",
                        "reb": f"{int(both['TRB'].sum())} / {int(both['reb'].sum())}",
                        "ast": f"{int(both['AST'].sum())} / {int(both['ast'].sum())}"})
        for k, v in STATS.items():
            x = both[both[k] != both[v]]
            if k != "MP" and len(x):
                print(f"  {name} {k}: " + ", ".join(f"{r.game_date} bref={r[k]} ours={r[v]}" for _, r in x.iterrows()))
    print(pd.DataFrame(summary).to_string(index=False))


if __name__ == "__main__":
    main()
