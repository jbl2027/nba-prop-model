"""Retrain the Milestone 6 minutes model on all history and publish it (champion + last 3 kept).

    python -m scripts.train_minutes --local data/models     # write to a local folder (dev / dry runs)
    python -m scripts.train_minutes                         # publish to Supabase Storage bucket `models`

Same data, features and settings as scripts/minutes_model.py (phase2 venv: lightgbm). Rounds: early stopping
on the last season with a model fit on the earlier ones, x1.1 for the refit on everything. Needs the local
backfill (historical as-of injury reports are local only), so it runs on the home PC.
"""
from __future__ import annotations

import argparse
import datetime as dt
import json
import logging
import subprocess
import time
from pathlib import Path

from nbaprops import artifacts
from scripts import minutes_model as mm
from scripts.run_baseline import BASE_SEASONS, SEASONS

log = logging.getLogger("train_minutes")
NAME = "minutes"
FILES = {q: f"q{int(q * 100):02d}.txt" for q in mm.QUANTS}


def choose_rounds(rows, feats: list[str]) -> int:
    """Early stopping on the last full backfill season with a model fit on the earlier ones, x1.1 for the refit
    (in-season retrains add the current season to the training rows, not to the round choice)."""
    last = BASE_SEASONS[-1]
    return int(mm.choose_rounds(rows[rows["season"] < last], rows[rows["season"] == last], feats) * 1.1)


def fit_all(rows, feats: list[str], rounds: int) -> dict:
    return {q: mm.fit_q(rows, rows["min"], feats, q, rounds) for q in mm.QUANTS}


def publish(store, models: dict, rows, feats: list[str], rounds: int, seconds: dict, extra: dict | None = None) -> tuple[str, dict]:
    """Upload a version and make it champion (the last 3 are kept for rollback)."""
    try:
        sha = subprocess.run(["git", "rev-parse", "--short", "HEAD"], capture_output=True, text=True).stdout.strip()
    except OSError:
        sha = ""
    meta = {"features": feats, "rounds": rounds, "quantiles": list(mm.QUANTS), "train_seasons": SEASONS,
            "data_through": str(rows["game_date"].max())[:10], "train_rows": len(rows), "git_sha": sha,
            "trained_utc": dt.datetime.now(dt.timezone.utc).isoformat(timespec="seconds"), "seconds": seconds, **(extra or {})}
    version = artifacts.publish(store, NAME, {f: models[q].model_to_string().encode() for q, f in FILES.items()}, meta)
    log.info("published %s %s (%d rows, %d rounds): %s", NAME, version, len(rows), rounds, seconds)
    return version, meta


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--local", help="publish to this folder instead of Supabase Storage")
    args = ap.parse_args()
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")
    t0 = time.time()
    d = mm.build()
    rows = d[mm.train_rows(d)]
    feats = mm.BASE + mm.SPREAD
    rounds = choose_rounds(rows, feats)
    t1 = time.time()
    models = fit_all(rows, feats, rounds)
    t2 = time.time()
    store = artifacts.LocalArtifacts(Path(args.local)) if args.local else artifacts.SupabaseArtifacts()
    version, meta = publish(store, models, rows, feats, rounds, {"build": round(t1 - t0), "fit": round(t2 - t1)})
    print(json.dumps({**meta, "version": version}, indent=1))


if __name__ == "__main__":
    main()
