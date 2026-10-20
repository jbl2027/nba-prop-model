"""Milestone 2: structural baseline vs season-to-date and last-10 averages, MAE per season.

    python -m scripts.run_baseline

Graded set: player-games with minutes ≥ 1 that passed the data quality gate and where the player has
at least one earlier game that season (so all three baselines exist). Buckets: all, and structural
projected minutes ≥ 24. 2021-22 and 2022-23 are tuning seasons (2021-22 also starts cold: no 2020-21
history); 2023-24, 2024-25 and 2025-26 are one-shot tests, reported separately.
Writes data/processed/baseline/projections.parquet and reports/m2_structural_baseline.md,
and the fitted inputs (padding in minutes, rookie minutes prior) to reference/structural_params.json.
"""
from __future__ import annotations

import argparse
import json
import logging
import os
from pathlib import Path

import pandas as pd

from nbaprops import structural as st

log = logging.getLogger("baseline")
ROOT = Path(__file__).resolve().parents[1]
OUT = ROOT / "data" / "processed"
BASE_SEASONS = ["2021-22", "2022-23", "2023-24", "2024-25", "2025-26"]
# in-season retrains / audits (scripts/monthly_retrain.py) add the synced current season; backtests never set it
SEASONS = BASE_SEASONS + [x for x in os.environ.get("NBAPROPS_EXTRA_SEASONS", "").split(",") if x and x not in BASE_SEASONS]
TUNING = ["2021-22", "2022-23"]
ROOKIE_SEASONS = ["2021-22", "2022-23", "2023-24", "2024-25"]   # user: rookie minutes prior fitted on 2021-25
PARAMS = ROOT / "reference" / "structural_params.json"           # frozen inputs for the daily pipeline
LABEL = {"min": "MIN", "pts": "PTS", "reb": "REB", "ast": "AST", "fg3m": "3PM", "stl": "STL", "blk": "BLK",
         "tov": "TOV", "pra": "PRA", "pr": "P+R", "pa": "P+A", "ra": "R+A"}
TARGETS = {"pts": 4.45, "reb": 1.84, "ast": 1.30, "fg3m": 0.84, "min": 4.6}  # spec §7, all games
BASELINES = {"sa": "season avg", "l10": "last 10", "proj": "structural"}


def load(name: str) -> pd.DataFrame:
    return pd.concat([pd.read_parquet(OUT / s / f"{name}.parquet") for s in SEASONS], ignore_index=True)


def graded(proj: pd.DataFrame, naive: pd.DataFrame, df: pd.DataFrame) -> pd.DataFrame:
    actual = st.add_combos(df[df["played"]].copy())[["game_id", "player_key"] + st.STATS]
    g = proj.merge(naive, on=["game_id", "player_key"]).merge(actual, on=["game_id", "player_key"])
    return g[(g["min"] >= 1) & g["sa_pts"].notna() & g["proj_pts"].notna()]


def mae_table(g: pd.DataFrame) -> pd.DataFrame:
    rows = []
    for (season, bucket), d in [((s, "all"), d) for s, d in g.groupby("season")] + \
                               [((s, "proj 24+"), d[d["proj_min"] >= 24]) for s, d in g.groupby("season")]:
        for stat in st.STATS:
            r = {"season": season, "bucket": bucket, "stat": LABEL[stat], "n": len(d)}
            for b in BASELINES:
                r[b] = (d[f"{b}_{stat}"] - d[stat]).abs().mean()
            rows.append(r)
    t = pd.DataFrame(rows)
    t["best"] = t[list(BASELINES)].idxmin(axis=1).map(BASELINES)
    t["vs_sa_pct"] = 100 * (t["proj"] / t["sa"] - 1)
    return t


def markdown(t: pd.DataFrame, opp: dict, kmin: dict, counts: dict) -> str:
    out = ["# Milestone 2: structural baseline (spec default k_s, h_s)", "",
           "MAE of each projection vs actual. Graded: minutes ≥ 1, passed the data quality gate, player has ≥ 1",
           "earlier game this season. Structural = padded/decayed per-minute rates × decayed minutes (no ML).",
           "Tuning seasons: 2021-22 (cold start, no earlier data), 2022-23. One-shot tests: 2023-24, 2024-25, 2025-26.",
           "", "## Graded player-games", "", "| season | played (min ≥ 1) | graded | graded proj 24+ |", "|---|---|---|---|"]
    for s, c in counts.items():
        out.append(f"| {s} | {c['played']:,} | {c['graded']:,} | {c['24']:,} |")
    for bucket in ["all", "proj 24+"]:
        for s in SEASONS:
            d = t[(t["season"] == s) & (t["bucket"] == bucket)]
            tag = " (tuning)" if s in TUNING else " (test)"
            out += ["", f"## {s}{tag}, {bucket}", "",
                    "| stat | season avg | last 10 | structural | vs season avg | spec target |", "|---|---|---|---|---|---|"]
            for r in d.itertuples():
                tgt = TARGETS.get(next(k for k, v in LABEL.items() if v == r.stat)) if bucket == "all" else None
                cells = [f"**{v:.3f}**" if v == min(r.sa, r.l10, r.proj) else f"{v:.3f}" for v in (r.sa, r.l10, r.proj)]
                out.append(f"| {r.stat} | {' | '.join(cells)} | {r.vs_sa_pct:+.1f}% | {tgt or ''} |")
    out += ["", "## Padding conversion (opportunities per player-minute, 2021-23)", "",
            "| component | spec k | unit | unit per min | k in minutes | half-life (games) |", "|---|---|---|---|---|---|"]
    for c, (k, unit, h) in st.COUNTS.items():
        out.append(f"| {c} | {k} | {unit} | {opp[unit]:.3f} | {kmin[c]:.1f} | {h:g} |")
    for p, (_, a, k, h) in st.PCTS.items():
        out.append(f"| {p} | {k} | {a} | – | – | {h:g} |")
    return "\n".join(out) + "\n"


def main() -> None:
    argparse.ArgumentParser().parse_args()
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")
    games, pg, tg = load("games"), load("player_games"), load("team_games")
    players = pd.read_parquet(OUT / "players.parquet")
    df = st.prepare(pg, games, players)
    tune = games[games["season"].isin(TUNING)]
    opp = st.opportunity_rates(tg[tg["game_id"].isin(tune["game_id"])], tune)
    kmin = st.padding_minutes(opp)
    log.info("opportunities per player-minute: %s", {k: round(v, 3) for k, v in opp.items()})
    rookie_min = st.fit_rookie_minutes(df, ROOKIE_SEASONS)
    log.info("rookie minutes prior: %s", {k: round(v, 1) for k, v in rookie_min.items()})
    PARAMS.write_text(json.dumps({"opportunity_rates": opp, "padding_minutes": kmin, "rookie_minutes": rookie_min,
                                  "opportunity_seasons": TUNING, "rookie_seasons": ROOKIE_SEASONS}, indent=2))
    proj = st.project(df, kmin, rookie_min)
    naive = st.naive_baselines(df)
    g = graded(proj, naive, df)
    played = df[df["played"] & (df["min"] >= 1)].groupby("season").size()
    counts = {s: {"played": int(played.get(s, 0)), "graded": int((g["season"] == s).sum()),
                  "24": int(((g["season"] == s) & (g["proj_min"] >= 24)).sum())} for s in SEASONS}
    t = mae_table(g)
    (OUT / "baseline").mkdir(exist_ok=True)
    proj.to_parquet(OUT / "baseline" / "projections.parquet", index=False)
    (ROOT / "reports").mkdir(exist_ok=True)
    (ROOT / "reports" / "m2_structural_baseline.md").write_text(markdown(t, opp, kmin, counts), encoding="utf-8")
    pd.set_option("display.width", 200)
    print(t[t["bucket"] == "all"].pivot(index="stat", columns="season", values=["sa", "l10", "proj"]).round(3)
          .reindex([LABEL[s] for s in st.STATS]).to_string())


if __name__ == "__main__":
    main()
