"""Retrain the Milestone 7 component rate models on all history and publish them (champion + last 3 kept).

    python -m scripts.train_rates --local data/models     # write to a local folder (dev / dry runs)
    python -m scripts.train_rates                         # publish to Supabase Storage bucket `models`

Per-component objective and blend weight from reference/rates_model.json (chosen on 2022-23); components with
lambda 0 keep the tuned structural rate and get no model. Rounds per component: early stopping on the last season
with a model fit on the earlier ones, x1.1 for the refit on everything. Runs on the home PC (needs the local
backfill and its as-of injury reports), like scripts/train_minutes.py. M7 runs live in shadow mode only
(NBAPROPS_RATES_SHADOW=on) until it wins on live data.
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
from scripts import rates_model as rm
from scripts.run_baseline import SEASONS

log = logging.getLogger("train_rates")
NAME = "rates"
ROOT = Path(__file__).resolve().parents[1]


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--local", help="publish to this folder instead of Supabase Storage")
    args = ap.parse_args()
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")
    t0 = time.time()
    choice = json.loads((ROOT / "reference" / "rates_model.json").read_text())["choice"]
    tuned = json.loads((ROOT / "reference" / "structural_tuned.json").read_text())
    d, feats = rm.cached_build()
    rows = d[mm.train_rows(d) & d["proj_min"].notna()]
    last = SEASONS[-1]
    t1 = time.time()
    files, rounds = {}, {}
    for c, ch in choice.items():
        if ch["lambda"] == 0:
            continue
        rounds[c] = int(rm.rounds_for(rows[rows["season"] < last], rows[rows["season"] == last], feats, c, ch["objective"]) * 1.1)
        files[f"{c}.txt"] = rm.fit(rows, feats, c, rounds[c], ch["objective"]).model_to_string().encode()
        log.info("%s: %s, %d rounds", c, ch["objective"], rounds[c])
    t2 = time.time()
    try:
        sha = subprocess.run(["git", "rev-parse", "--short", "HEAD"], capture_output=True, text=True).stdout.strip()
    except OSError:
        sha = ""
    meta = {"features": feats, "choice": choice, "rounds": rounds, "k_scale": tuned["k_scale"], "h_scale": tuned["h_scale"],
            "train_seasons": SEASONS, "data_through": str(rows["game_date"].max())[:10], "train_rows": len(rows),
            "git_sha": sha, "trained_utc": dt.datetime.now(dt.timezone.utc).isoformat(timespec="seconds"),
            "seconds": {"build": round(t1 - t0), "fit": round(t2 - t1)}}
    store = artifacts.LocalArtifacts(Path(args.local)) if args.local else artifacts.SupabaseArtifacts()
    version = artifacts.publish(store, NAME, files, meta)
    log.info("published %s %s (%d rows): build %ds, fit %ds", NAME, version, len(rows), meta["seconds"]["build"],
             meta["seconds"]["fit"])
    print(json.dumps({k: v for k, v in {**meta, "version": version}.items() if k != "features"}, indent=1))


if __name__ == "__main__":
    main()
