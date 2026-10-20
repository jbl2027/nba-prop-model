"""Champion vs Milestone 7 shadow on live data (spec 8.4 champion/challenger), from the grades table.

    python -m scripts.shadow_report                         # Supabase (live grades)
    python -m scripts.shadow_report --local-dir DIR         # a replay's local store (plumbing checks only)

Pairs every graded champion row with its shadow row (run_id + '~m7', same game and player): same minutes, P(play),
status and as-of time, so the comparison isolates the rates. One pair per player-game: the last version before tip
(as the dashboard's v_results). Promotion rule (spec 8.4, adapted until Milestone 8 distributions run live: MAE in
place of CRPS): >= 14 days and >= 1,500 player-games; overall error (mean over PTS, REB, AST, 3PM, STL, BLK, TOV of
shadow MAE / champion MAE) lower with a game-clustered bootstrap p < 0.05; no stat's MAE worse by more than 1%. No promotion inside the season-start freeze (reference/learning_loop.json).
"""
from __future__ import annotations

import argparse
import datetime as dt
from pathlib import Path

import numpy as np
import pandas as pd

from nbaprops import monitor
from nbaprops.pipeline.rates_live import SUFFIX
from nbaprops.pipeline.store import LocalStore, SupabaseStore

STATS = ["pts", "reb", "ast", "fg3m", "stl", "blk", "tov", "pra", "pr", "pa", "ra"]
CORE = ["pts", "reb", "ast", "fg3m", "stl", "blk", "tov"]
MIN_DAYS, MIN_N, ALPHA, MAX_WORSE = 14, 1500, 0.05, 0.01


def pairs(g: pd.DataFrame) -> pd.DataFrame:
    g = g[g["played"].astype(bool) & ~g["dq_excluded"].astype(bool)]
    sh = g[g["run_kind"].str.endswith("shadow")].copy()
    ch = g[~g["run_kind"].str.endswith("shadow")].copy()
    sh["run_id"] = sh["run_id"].str.removesuffix(SUFFIX)
    m = ch.merge(sh, on=["run_id", "game_id", "player_key"], suffixes=("_c", "_s"))
    m = m.sort_values("run_id").drop_duplicates(["game_id", "player_key"], keep="last")   # run_id sorts by as-of
    return m


def bootstrap_p(m: pd.DataFrame, n_boot: int = 2000, seed: int = 7) -> tuple[float, float]:
    """Overall relative error (shadow / champion, mean over CORE) and P(overall >= 1) under game resampling."""
    games = m["game_id"].to_numpy()
    uniq, inv = np.unique(games, return_inverse=True)
    ec = np.stack([np.abs(m[f"err_{s}_c"].to_numpy(float)) for s in CORE], 1)
    es = np.stack([np.abs(m[f"err_{s}_s"].to_numpy(float)) for s in CORE], 1)
    sc = np.zeros((len(uniq), len(CORE))); ss = np.zeros_like(sc)
    np.add.at(sc, inv, ec); np.add.at(ss, inv, es)
    rel = lambda w: float(np.mean((w @ ss) / (w @ sc)))
    obs = rel(np.ones(len(uniq)))
    rng = np.random.default_rng(seed)
    boots = np.array([rel(np.bincount(rng.integers(0, len(uniq), len(uniq)), minlength=len(uniq))) for _ in range(n_boot)])
    return obs, float(np.mean(boots >= 1.0))


def evaluate(m: pd.DataFrame) -> dict:
    """The promotion rule on paired grades (also run nightly by nbaprops/monitor.py -> challenger_status)."""
    days = int(m["game_date_c"].nunique())
    obs, p = bootstrap_p(m)
    table, worse = [], []
    for s in STATS:
        c, h = m[f"err_{s}_c"].abs().mean(), m[f"err_{s}_s"].abs().mean()
        table.append((s, float(c), float(h)))
        if s in CORE and h > c * (1 + MAX_WORSE):
            worse.append(s.upper())
    checks = {f">= {MIN_DAYS} days": days >= MIN_DAYS, f">= {MIN_N:,} player-games": len(m) >= MIN_N,
              f"overall lower, p < {ALPHA} (overall {obs:.4f}, p = {p:.3f})": bool(obs < 1 and p < ALPHA),
              f"no stat worse by > {MAX_WORSE:.0%}" + (f" (worse: {', '.join(worse)})" if worse else ""): not worse}
    return {"days": days, "n": len(m), "games": int(m["game_id"].nunique()), "overall": obs, "p": p, "worse": worse,
            "checks": checks, "pass": all(checks.values()), "table": table,
            "from": str(m["game_date_c"].min()), "to": str(m["game_date_c"].max())}


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--local-dir")
    args = ap.parse_args()
    store = LocalStore(Path(args.local_dir)) if args.local_dir else SupabaseStore()
    g = store.read("grades", "*")
    m = pairs(g) if len(g) else pd.DataFrame()
    if len(m) and not args.local_dir:
        m = m[m["run_kind_c"] == "live"]                  # test runs (--include-started) do not count
    if not len(m):
        print("No paired champion / shadow grades yet.")
        return
    r = evaluate(m)
    md = [f"## M7 shadow vs champion ({r['from']} to {r['to']}: {r['days']} days, {r['n']:,} player-games, {r['games']} games)", "",
          "| stat | champion MAE | shadow MAE | change |", "|---|---|---|---|"]
    md += [f"| {s.upper()} | {c:.3f} | {h:.3f} | {h / c - 1:+.1%} |" for s, c, h in r["table"]]
    md += ["", "| promotion check | pass |", "|---|---|"] + [f"| {k} | {'yes' if v else 'no'} |" for k, v in r["checks"].items()]
    fr = monitor.frozen(dt.date.fromisoformat(r["to"]))
    verdict = ("Promote M7 (all checks pass; promotion is the user's call)" if r["pass"] and not fr else
               "All checks pass, but promotions are frozen (season-start freeze)" if r["pass"] else
               "Keep the champion; M7 stays in shadow")
    md += ["", f"**{verdict}.**"]
    print("\n".join(md))


if __name__ == "__main__":
    main()
