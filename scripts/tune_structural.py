"""Milestone 4: walk-forward grid search of k_s (padding) and h_s (half-life) per component on 2021-22/2022-23.

    python -m scripts.tune_structural

Every projection is already walk-forward (each row uses only earlier games). Graded rows: played >= 1 min,
team-game passed the quality gate, at least one earlier game that season (as in run_baseline).
Each component's rate uses only its own (k, h), so components are tuned independently:
  stage 1  counts (fg2a fg3a fta oreb dreb ast stl blk tov): coarse 8x8 grid of (k, h) multipliers on the
           spec defaults, objective = that component's count MAE (proj_min x rate vs actual); then a local
           5x5 refinement around each winner.
  stage 2  percentages (fg2 fg3 ft) with the tuned counts: same grids, objective = makes MAE.
Then defaults vs tuned on every season (tuning seasons in-sample; 2023-24, 2024-25, 2025-26 one-shot tests)
with the promotion checks adapted from spec 8.4 to point projections (CRPS needs Milestone 8):
  (a) pooled test seasons: game-clustered paired bootstrap of the normalized loss (sum over the 7 stats of
      |error| / default MAE), p < 0.05;  (b) no stat's MAE worse by > 1% in any test season.
Writes reports/m4_tuning.md and reference/structural_tuned.json (not used by the live pipeline).
"""
from __future__ import annotations

import json
import logging
import time
from pathlib import Path

import numpy as np
import pandas as pd

from nbaprops import structural as st
from scripts.run_baseline import LABEL, OUT, PARAMS, SEASONS, load

log = logging.getLogger("tune")
ROOT = Path(__file__).resolve().parents[1]
TUNE = ["2021-22", "2022-23"]
TESTS = ["2023-24", "2024-25", "2025-26"]
GRID = [0.25, 0.5, 0.75, 1.0, 1.5, 2.0, 3.0, 4.0]
LOCAL = [0.7, 0.85, 1.0, 1.2, 1.4]
COUNTS, PCTS = list(st.COUNTS), list(st.PCTS)
MAKES = {p: m for p, (m, _, _, _) in st.PCTS.items()}
BASE7 = ["pts", "reb", "ast", "fg3m", "stl", "blk", "tov"]
SHOW = ["min", "pts", "reb", "ast", "fg3m", "stl", "blk", "tov", "pra", "pr", "pa", "ra"]


class Runner:
    def __init__(self):
        p = json.loads(PARAMS.read_text())
        self.kmin, self.rmin = p["padding_minutes"], p["rookie_minutes"]
        games, pg = load("games"), load("player_games")
        self.df = st.prepare(pg, games, pd.read_parquet(OUT / "players.parquet"))
        self.actual = st.add_combos(self.df[self.df["played"]].copy())
        self.passes = 0

    def project(self, ks: dict, hs: dict) -> pd.DataFrame:
        self.passes += 1
        p = st.project(self.df, self.kmin, self.rmin, k_scale=ks, h_scale=hs)
        g = p["played"] & (self.df["min"] >= 1).values & (p["n_season"] >= 1)
        return p[g]

    def errors(self, p: pd.DataFrame, cols: list[str], seasons: list[str]) -> dict[str, float]:
        p = p[p["season"].isin(seasons)]
        a = self.actual.loc[p.index]
        return {c: float((p[f"proj_{c}"] - a[c]).abs().mean()) for c in cols}


def search(r: Runner, comps: list[str], target: dict[str, str], fixed_k: dict, fixed_h: dict) -> tuple[dict, dict, list]:
    """Per component (k, h) multipliers minimizing the target column's MAE on the tuning seasons."""
    rows = []
    cols = [target[c] for c in comps]
    for km in GRID:
        for hm in GRID:
            p = r.project({**fixed_k, **{c: km for c in comps}}, {**fixed_h, **{c: hm for c in comps}})
            e = r.errors(p, cols, TUNE)
            rows += [{"comp": c, "k": km, "h": hm, "mae": e[target[c]], "stage": "coarse"} for c in comps]
    t = pd.DataFrame(rows)
    best = t.loc[t.groupby("comp")["mae"].idxmin()].set_index("comp")
    for kl in LOCAL:
        for hl in LOCAL:
            ks = {**fixed_k, **{c: best.loc[c, "k"] * kl for c in comps}}
            hs = {**fixed_h, **{c: best.loc[c, "h"] * hl for c in comps}}
            e = r.errors(r.project(ks, hs), cols, TUNE)
            rows += [{"comp": c, "k": ks[c], "h": hs[c], "mae": e[target[c]], "stage": "local"} for c in comps]
    t = pd.DataFrame(rows)
    best = t.loc[t.groupby("comp")["mae"].idxmin()].set_index("comp")
    return best["k"].to_dict(), best["h"].to_dict(), rows


def bootstrap(p0: pd.DataFrame, p1: pd.DataFrame, actual: pd.DataFrame, n: int = 2000, seed: int = 0) -> tuple[float, float]:
    """Mean per-player-game normalized loss difference (tuned - default) and game-clustered p(diff >= 0)."""
    a = actual.loc[p0.index]
    scale = {s: (p0[f"proj_{s}"] - a[s]).abs().mean() for s in BASE7}
    l0 = sum((p0[f"proj_{s}"] - a[s]).abs() / scale[s] for s in BASE7)
    l1 = sum((p1[f"proj_{s}"] - a[s]).abs() / scale[s] for s in BASE7)
    d = (l1 - l0).groupby(p0["game_id"]).agg(["sum", "count"])
    rng = np.random.default_rng(seed)
    idx = rng.integers(0, len(d), size=(n, len(d)))
    boot = d["sum"].values[idx].sum(1) / d["count"].values[idx].sum(1)
    return float(d["sum"].sum() / d["count"].sum()), float((boot >= 0).mean())


def main() -> None:
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")
    t0 = time.time()
    r = Runner()
    k1, h1, rows1 = search(r, COUNTS, {c: c for c in COUNTS}, {}, {})
    log.info("counts done (%d passes): k %s h %s", r.passes, k1, h1)
    k2, h2, rows2 = search(r, PCTS, MAKES, k1, h1)
    log.info("pcts done (%d passes): k %s h %s", r.passes, k2, h2)
    ks, hs = {**k1, **k2}, {**h1, **h2}
    p0, p1 = r.project({}, {}), r.project(ks, hs)

    per = []
    for s in SEASONS:
        for bucket in ("all", "proj 24+"):
            m = p0["season"] == s
            if bucket != "all":
                m &= p0["proj_min"] >= 24
            e0, e1 = r.errors(p0[m], SHOW, [s]), r.errors(p1[m], SHOW, [s])
            per += [{"season": s, "bucket": bucket, "stat": LABEL[x], "default": e0[x], "tuned": e1[x],
                     "n": int(m.sum())} for x in SHOW]
    per = pd.DataFrame(per)
    per["pct"] = 100 * (per["tuned"] / per["default"] - 1)
    tests = p0["season"].isin(TESTS)
    diff, pval = bootstrap(p0[tests], p1[tests], r.actual)
    seas = {s: bootstrap(p0[p0["season"] == s], p1[p1["season"] == s], r.actual) for s in SEASONS}
    worst = per[(per["season"].isin(TESTS)) & (per["bucket"] == "all") & (per["stat"] != "MIN")]
    worse = worst[worst["pct"] > 1.0]
    promote = pval < 0.05 and diff < 0 and worse.empty

    out = {"k_scale": ks, "h_scale": hs, "tuning_seasons": TUNE, "grid": GRID, "local": LOCAL,
           "test_pooled": {"mean_normalized_loss_diff": diff, "bootstrap_p": pval},
           "promote": bool(promote)}
    (ROOT / "reference" / "structural_tuned.json").write_text(json.dumps(out, indent=2))
    pd.DataFrame(rows1 + rows2).to_csv(ROOT / "reports" / "m4_tuning_grid.csv", index=False)

    md = ["# Milestone 4: k_s / h_s grid search (tuned on 2021-22 + 2022-23)", "",
          f"{r.passes} walk-forward projection passes, {time.time() - t0:.0f} s. Multipliers are relative to the spec "
          "defaults (k = padding, h = half-life; DARKO half-lives). Coarse grid " + ", ".join(map(str, GRID))
          + ", then local ×" + ", ".join(map(str, LOCAL)) + " around each winner. Full grid: reports/m4_tuning_grid.csv.",
          "", "## Tuned parameters", "", "| component | k × | h × | k (tuned) | h (tuned, games) | tuning MAE default → tuned |",
          "|---|---|---|---|---|---|"]
    grid = pd.DataFrame(rows1 + rows2)
    for c in COUNTS + PCTS:
        d = grid[(grid["comp"] == c)]
        dflt = d[(d["k"] == 1.0) & (d["h"] == 1.0) & (d["stage"] == "coarse")]["mae"].iloc[0]
        k_def = r.kmin[c] if c in st.COUNTS else st.PCTS[c][2]
        h_def = st.COUNTS[c][2] if c in st.COUNTS else st.PCTS[c][3]
        lo, hi = min(GRID) * min(LOCAL), max(GRID) * max(LOCAL)
        edge = lambda v: " (edge)" if np.isclose(v, lo) or np.isclose(v, hi) else ""
        md.append(f"| {c} | {ks[c]:.3g}{edge(ks[c])} | {hs[c]:.3g}{edge(hs[c])} | {k_def * ks[c]:.1f} | {h_def * hs[c]:.1f} | "
                  f"{dflt:.4f} → {d['mae'].min():.4f} ({100 * (d['mae'].min() / dflt - 1):+.2f}%) |")
    md += ["", "## Default vs tuned, MAE by season (all graded player-games)", "",
           "| stat | " + " | ".join(f"{s}{' (tune)' if s in TUNE else ''}" for s in SEASONS) + " |",
           "|---|" + "---|" * len(SEASONS)]
    for x in SHOW:
        cells = []
        for s in SEASONS:
            q = per[(per["season"] == s) & (per["bucket"] == "all") & (per["stat"] == LABEL[x])].iloc[0]
            cells.append(f"{q.default:.3f} → {q.tuned:.3f} ({q.pct:+.1f}%)")
        md.append(f"| {LABEL[x]} | " + " | ".join(cells) + " |")
    md += ["", "## Projected 24+ minutes", "", "| stat | " + " | ".join(SEASONS) + " |", "|---|" + "---|" * len(SEASONS)]
    for x in SHOW:
        cells = []
        for s in SEASONS:
            q = per[(per["season"] == s) & (per["bucket"] == "proj 24+") & (per["stat"] == LABEL[x])].iloc[0]
            cells.append(f"{q.default:.3f} → {q.tuned:.3f} ({q.pct:+.1f}%)")
        md.append(f"| {LABEL[x]} | " + " | ".join(cells) + " |")
    md += ["", "## Promotion checks (spec 8.4 adapted to point projections)", "",
           "Normalized loss = Σ over PTS, REB, AST, 3PM, STL, BLK, TOV of |error| / default MAE; negative = tuned better.",
           "", "| set | mean loss diff | game-clustered bootstrap p(tuned ≥ default) |", "|---|---|---|"]
    for s in SEASONS:
        md.append(f"| {s}{' (tuning, in-sample)' if s in TUNE else ''} | {seas[s][0]:+.4f} | {seas[s][1]:.3f} |")
    md += [f"| **tests pooled** | **{diff:+.4f}** | **{pval:.3f}** |", "",
           f"- (a) pooled test improvement, p < 0.05: **{'pass' if pval < 0.05 and diff < 0 else 'fail'}**",
           f"- (b) no stat worse by > 1% in any test season: **{'pass' if worse.empty else 'fail: ' + ', '.join(f'{w.stat} {w.season} {w.pct:+.1f}%' for w in worse.itertuples())}**",
           f"- **Recommendation: {'promote' if promote else 'keep the defaults'}** (not applied: the live pipeline on main is unchanged)"]
    (ROOT / "reports" / "m4_tuning.md").write_text("\n".join(md) + "\n", encoding="utf-8")
    print("\n".join(md))


if __name__ == "__main__":
    main()
