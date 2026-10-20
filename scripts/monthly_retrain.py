"""Monthly retrain of the Milestone 6 minutes champion: one command on the home PC (phase2 venv).

    python -m scripts.monthly_retrain              # sync + injury backfill + challenger check + publish if it passes
    python -m scripts.monthly_retrain --dry-run    # everything except publishing
    python -m scripts.monthly_retrain --sync-only  # current season -> data/processed (also before feature audits)
    (--force publishes inside the season-start freeze or when the check fails: only on the user's say-so)

Steps (each logged; reports/retrain_<date>.md at the end):
1. Sync the current season from Supabase into data/processed/<season>/ (final games of history types, player box
   rows, team box rows, team context, and per game the last spread/total snapshot stamped <= tip - 60).
2. Official injury reports for that season (scripts.injury_backfill download / parse / asof; resumable, cached PDFs).
3. Challenger check, rule fixed before the first retrain: a candidate with the champion's recipe and rounds, trained
   on everything up to the window minus a 1-day embargo, vs the champion on the last 14 days of the season (>= 1,500
   graded player-games). Pass = mean pinball loss (q10 / q50 / q90) not higher than the champion's and no quantile
   worse by more than 1% (a refit of the same model on more data, so no significance test is required; the
   game-clustered bootstrap p is reported). No publish inside the season-start freeze.
4. If it passes: refit on everything (rounds re-chosen as scripts/train_minutes.py) and publish as champion (Storage
   keeps the last 3; artifacts.rollback(store, "minutes") restores the previous one). Live runs pick it up next run.
"""
from __future__ import annotations

import argparse
import datetime as dt
import json
import logging
import os
import subprocess
import sys
import time
from pathlib import Path

import numpy as np
import pandas as pd

ROOT = Path(__file__).resolve().parents[1]
OUT = ROOT / "data" / "processed"
HISTORY = ("regular", "playin", "playoffs")
WINDOW_DAYS, MIN_WINDOW_ROWS, MAX_WORSE = 14, 1500, 0.01
log = logging.getLogger("monthly_retrain")


def _chunks(xs: list[str], n: int = 150):
    for i in range(0, len(xs), n):
        yield xs[i:i + n]


def sync(season: str) -> dict[str, int]:
    """Supabase -> data/processed/<season>/*.parquet (same columns as the backfill files)."""
    from nbaprops.pipeline.store import SupabaseStore
    st = SupabaseStore()
    g = st.read("games", "*", {"season": f"eq.{season}"})
    g = g[g["season_type"].isin(HISTORY) & g["home_score"].notna()].copy()
    ids = sorted(g["game_id"].astype(str))
    if not ids:
        raise SystemExit(f"no final {season} games in Supabase yet")
    read = lambda t: pd.concat([st.read(t, "*", {"game_id": f"in.({','.join(c)})"}) for c in _chunks(ids)], ignore_index=True)
    pg, tg, ctx, ln = read("player_games"), read("team_games"), read("team_context"), read("game_lines")
    tips = pd.to_datetime(g.set_index("game_id")["tip_utc"], utc=True)
    ln["fetched"] = pd.to_datetime(ln["fetched_at_utc"], utc=True)
    ln = ln[ln["fetched"] <= ln["game_id"].map(tips) - pd.Timedelta(minutes=60)]       # point in time (tip - 60)
    ln = ln.sort_values("fetched").drop_duplicates("game_id", keep="last").drop(columns="fetched")
    d = OUT / season
    d.mkdir(parents=True, exist_ok=True)
    out = {}
    for name, df in (("games", g), ("player_games", pg), ("team_games", tg), ("team_context", ctx), ("game_lines", ln)):
        ref = pd.read_parquet(OUT / "2025-26" / f"{name}.parquet", columns=None).columns
        missing = [c for c in ref if c not in df]
        for c in missing:
            df[c] = None
        if missing:
            log.warning("%s: columns not in Supabase, left null: %s", name, missing)
        df[list(ref)].to_parquet(d / f"{name}.parquet", index=False)
        out[name] = len(df)
    log.info("synced %s: %s", season, out)
    return out


def injury_backfill(season: str) -> None:
    for stage in ("download", "parse", "asof"):
        log.info("injury reports: %s", stage)
        subprocess.run([sys.executable, "-m", "scripts.injury_backfill", "--stage", stage, "--seasons", season],
                       cwd=ROOT, check=True)


def pinball(models: dict, X: pd.DataFrame, y: np.ndarray) -> dict[float, np.ndarray]:
    out = {}
    for q, b in models.items():
        p = b.predict(X)
        out[q] = np.where(y >= p, q * (y - p), (1 - q) * (p - y))
    return out


def train_stage(args, season: str) -> int:
    import lightgbm as lgb
    from nbaprops import artifacts, monitor
    from scripts import learning_common as lc
    from scripts import minutes_model as mm
    from scripts import train_minutes as tm
    t0 = time.time()
    store = artifacts.LocalArtifacts(Path(args.local)) if args.local else artifacts.SupabaseArtifacts()
    files, cmeta = artifacts.load(store, "minutes", list(tm.FILES.values()))
    champ = {q: lgb.Booster(model_str=files[f].decode()) for q, f in tm.FILES.items()}
    d = mm.build()
    feats = cmeta["features"]
    rows = d[mm.train_rows(d)]
    graded = d[mm.graded(d) & (d["season"] == season)]
    end = pd.Timestamp(args.window_end) if args.window_end else pd.to_datetime(graded["game_date"]).max()
    start = end - pd.Timedelta(days=WINDOW_DAYS - 1)
    gd = pd.to_datetime(graded["game_date"])
    win = graded[(gd >= start) & (gd <= end)]
    today = dt.date.today()
    md = [f"# Monthly retrain {today} (minutes champion {cmeta.get('version')}, data through {cmeta.get('data_through')})", "",
          f"Season {season} synced through {end.date()}; window {start.date()} to {end.date()}: {len(win):,} graded player-games.", ""]
    if len(win) < MIN_WINDOW_ROWS:
        md.append(f"Window has fewer than {MIN_WINDOW_ROWS:,} player-games: no check possible, nothing published.")
        return finish(md, 0)
    cand_rows = rows[pd.to_datetime(rows["game_date"]) < start - pd.Timedelta(days=1)]
    cand = tm.fit_all(cand_rows, feats, int(cmeta["rounds"]))
    y = win["min"].to_numpy(float)
    pc, pn = pinball(champ, win[feats], y), pinball(cand, win[feats], y)
    lc_, ln_ = np.mean([v.mean() for v in pc.values()]), np.mean([v.mean() for v in pn.values()])
    delta = np.mean(np.stack(list(pn.values())), 0) - np.mean(np.stack(list(pc.values())), 0)
    p = lc.paired_bootstrap(delta, win["game_id"].to_numpy())
    worse = [q for q in pc if pn[q].mean() > pc[q].mean() * (1 + MAX_WORSE)]
    md += ["| quantile | champion pinball | candidate pinball | change |", "|---|---|---|---|"]
    md += [f"| q{int(q * 100):02d} | {pc[q].mean():.4f} | {pn[q].mean():.4f} | {pn[q].mean() / pc[q].mean() - 1:+.2%} |" for q in pc]
    md += [f"| mean | {lc_:.4f} | {ln_:.4f} | {ln_ / lc_ - 1:+.2%} |", "",
           f"Median MAE: champion {np.mean(np.abs(champ[0.5].predict(win[feats]) - y)):.3f}, candidate "
           f"{np.mean(np.abs(cand[0.5].predict(win[feats]) - y)):.3f}. Game-clustered bootstrap P(candidate not better) = {p:.3f}.", ""]
    ok = ln_ <= lc_ and not worse
    fr = monitor.frozen(today)
    md.append(f"Check: {'PASS' if ok else 'FAIL'}" + (f" (worse by > 1%: {worse})" if worse else "")
              + ("; season-start freeze in force" if fr else ""))
    if args.dry_run or ((not ok or fr) and not args.force):
        md.append("Nothing published" + (" (dry run)." if args.dry_run else "."))
        return finish(md, 0)
    rounds = tm.choose_rounds(rows, feats)
    models = tm.fit_all(rows, feats, rounds)
    version, meta = tm.publish(store, models, rows, feats, rounds, {"total": round(time.time() - t0)},
                               {"retrain": {"window": [str(start.date()), str(end.date())], "champion_before": cmeta.get("version"),
                                            "pinball_champion": lc_, "pinball_candidate": ln_, "bootstrap_p": p,
                                            "forced": bool(args.force and (not ok or fr))}})
    md.append(f"Published minutes {version} ({len(rows):,} rows through {meta['data_through']}, {rounds} rounds). "
              f"Rollback: python -c \"from nbaprops import artifacts; print(artifacts.rollback(artifacts.SupabaseArtifacts(), 'minutes'))\"")
    return finish(md, 0)


def finish(md: list[str], code: int) -> int:
    path = ROOT / "reports" / f"retrain_{dt.date.today().isoformat()}.md"
    path.write_text("\n".join(md) + "\n", encoding="utf-8")
    print("\n".join(md))
    print(f"\nwritten {path.relative_to(ROOT)}")
    return code


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--season", help="default: the current season")
    ap.add_argument("--dry-run", action="store_true")
    ap.add_argument("--sync-only", action="store_true")
    ap.add_argument("--skip-sync", action="store_true")
    ap.add_argument("--force", action="store_true")
    ap.add_argument("--local", help="artifacts folder instead of Supabase Storage (tests)")
    ap.add_argument("--window-end", help="last date of the 14-day check window (default: the last synced game; checks)")
    ap.add_argument("--train-stage", action="store_true", help=argparse.SUPPRESS)
    args = ap.parse_args()
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")
    from nbaprops.pipeline.inputs import season_of
    season = args.season or season_of(dt.date.today())
    if args.train_stage:
        sys.exit(train_stage(args, season))
    if not args.skip_sync:
        sync(season)
        injury_backfill(season)
    if args.sync_only:
        return
    env = {**os.environ, "NBAPROPS_EXTRA_SEASONS": season, "PYTHONIOENCODING": "utf-8"}
    cmd = [sys.executable, "-m", "scripts.monthly_retrain", "--train-stage", "--season", season]
    cmd += [f for f, on in (("--dry-run", args.dry_run), ("--force", args.force)) if on]
    cmd += ["--local", args.local] if args.local else []
    cmd += ["--window-end", args.window_end] if args.window_end else []
    sys.exit(subprocess.run(cmd, cwd=ROOT, env=env).returncode)


if __name__ == "__main__":
    main()
