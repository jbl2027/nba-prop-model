"""Opening-night cold start backtest: each player's FIRST 1, 5 and 10 games of 2023-24, 2024-25, 2025-26.

    python -m scripts.backtest_cold_start

Methods (graded on games played, min ≥ 1, passed the data quality gate):
  carryover      structural projection frozen at the player's first game of the season, i.e. only the
                 previous season's decayed estimate + 25% pull toward the prior (what opening night uses)
  last-season    previous season per-game average, frozen
  live-updating  structural projection re-made before every game (what the daily pipeline will do)
Veterans = played in the previous season. Team changers = first team of the season != last team of the
previous season (team-changer rule on vs off). No-history players graded separately (draft-bucket
minutes prior + position-average rates). Writes reports/m3_cold_start.md.
"""
from __future__ import annotations

import json
from pathlib import Path

import pandas as pd

from nbaprops import structural as st
from scripts.run_baseline import LABEL, OUT, PARAMS, ROOKIE_SEASONS, load

ROOT = Path(__file__).resolve().parents[1]
TESTS = ["2023-24", "2024-25", "2025-26"]
PREV = {"2023-24": "2022-23", "2024-25": "2023-24", "2025-26": "2024-25"}
WINDOWS = [1, 5, 10]
SHOW = ["min", "pts", "reb", "ast", "fg3m", "stl", "blk", "tov", "pra"]


def season_rows(proj: pd.DataFrame, actual: pd.DataFrame, season: str) -> pd.DataFrame:
    a = actual[(actual["season"] == season) & (actual["min"] >= 1)]
    p = proj[proj["season"] == season].merge(a[["game_id", "player_key"] + st.STATS], on=["game_id", "player_key"])
    p = p.sort_values("tip_utc")
    p["game_no"] = p.groupby("player_key").cumcount() + 1
    return p[p["game_no"] <= max(WINDOWS)]


def frozen(p: pd.DataFrame) -> pd.DataFrame:
    """Copy each player's game-1 projection onto his games 1..10."""
    cols = [f"proj_{s}" for s in st.STATS]
    first = p[p["game_no"] == 1].set_index("player_key")[cols]
    return p.drop(columns=cols).join(first, on="player_key")


def mae(d: pd.DataFrame, pred: str) -> dict:
    return {s: (d[f"{pred}{s}"] - d[s]).abs().mean() for s in SHOW}


def table(title: str, rows: list[tuple[str, int, dict]]) -> list[str]:
    out = ["", f"### {title}", "", "| method | n | " + " | ".join(LABEL[s] for s in SHOW) + " |",
           "|---|---|" + "---|" * len(SHOW)]
    best = {s: min(r[2][s] for r in rows) for s in SHOW}
    for name, n, m in rows:
        out.append(f"| {name} | {n:,} | " + " | ".join(
            (f"**{m[s]:.2f}**" if m[s] == best[s] else f"{m[s]:.2f}") for s in SHOW) + " |")
    return out


def main() -> None:
    params = json.loads(PARAMS.read_text())
    games, pg = load("games"), load("player_games")
    df = st.prepare(pg, games, pd.read_parquet(OUT / "players.parquet"))
    on = st.project(df, params["padding_minutes"], params["rookie_minutes"], team_change_rule=True)
    off = st.project(df, params["padding_minutes"], params["rookie_minutes"], team_change_rule=False)
    actual = st.add_combos(df[df["played"]].copy())[["game_id", "player_key", "season", "team"] + st.STATS]

    md = ["# Cold start: first 1 / 5 / 10 games of each test season", "",
          "Carryover = structural projection frozen at game 1 (previous season's decayed estimate + 25% pull "
          "toward the prior), i.e. exactly what opening night has. Last-season = previous season per-game "
          "average. Live-updating = re-projected before every game. MAE; bold = best in column.",
          f"Rookie minutes prior fitted on {', '.join(ROOKIE_SEASONS)} (2025-26 rookies are out of sample)."]
    summary = []
    for s in TESTS:
        prev = actual[actual["season"] == PREV[s]]
        last_avg = prev.groupby("player_key")[st.STATS].mean().add_prefix("ls_")
        last_team = prev.sort_values("game_id").groupby("player_key")["team"].last() if False else \
            prev.merge(games[["game_id", "tip_utc"]], on="game_id").sort_values("tip_utc").groupby("player_key")["team"].last()
        p_on, p_off = season_rows(on, actual, s), season_rows(off, actual, s)
        f_on, f_off = frozen(p_on), frozen(p_off)
        vet = f_on["player_key"].isin(last_avg.index)
        f_on = f_on.join(last_avg, on="player_key")
        first_team = p_on[p_on["game_no"] == 1].set_index("player_key")["team"]
        changer = first_team[first_team != last_team.reindex(first_team.index)].index.intersection(last_avg.index)
        md += ["", f"## {s} (previous season {PREV[s]})"]
        for w in WINDOWS:
            k = f_on["game_no"] <= w
            v = k & vet
            tc = k & f_on["player_key"].isin(changer)
            rows = [("carryover", int(v.sum()), mae(f_on[v], "proj_")),
                    ("last-season avg", int(v.sum()), mae(f_on[v], "ls_")),
                    ("live-updating", int(v.sum()), mae(p_on[v.values], "proj_"))]
            md += table(f"Veterans, games 1-{w}" if w > 1 else "Veterans, game 1", rows)
            summary.append((s, w, rows))
            tc_rows = [("carryover, team-change rule ON", int(tc.sum()), mae(f_on[tc], "proj_")),
                       ("carryover, rule OFF", int(tc.sum()), mae(f_off[tc.values], "proj_")),
                       ("last-season avg", int(tc.sum()), mae(f_on[tc], "ls_")),
                       ("live-updating, rule ON", int(tc.sum()), mae(p_on[tc.values], "proj_")),
                       ("live-updating, rule OFF", int(tc.sum()), mae(p_off[tc.values], "proj_"))]
            md += table(f"Team changers ({len(changer)} players), games 1-{w}", tc_rows)
            rk = k & (p_on["n_hist"].groupby(p_on["player_key"]).transform("first") == 0).values
            flat = f_on[rk].assign(**{f"flat_{x}": f_on.loc[rk, f"proj_{x}"] for x in st.STATS})
            flat["flat_min"] = params["rookie_minutes"]["unknown"]
            md += table(f"No-history players, games 1-{w}",
                        [("carryover = draft-bucket prior", int(rk.sum()), mae(f_on[rk], "proj_")),
                         ("flat rookie minutes mean (MIN only)", int(rk.sum()), mae(flat, "flat_")),
                         ("live-updating", int(rk.sum()), mae(p_on[rk.values], "proj_"))])
    (ROOT / "reports" / "m3_cold_start.md").write_text("\n".join(md) + "\n", encoding="utf-8")
    for s, w, rows in summary:
        print(s, f"games 1-{w}", {name: {k: round(v, 2) for k, v in m.items() if k in ("min", "pts", "reb", "ast", "pra")}
                                  for name, n, m in rows}, rows[0][1])


if __name__ == "__main__":
    main()
