"""Feature registry (spec 8.3): structure check and the acceptance test for a feature group (home PC).

    python -m scripts.feature_registry --check
    python -m scripts.feature_registry --evaluate GROUP --model minutes|rates [--candidate f1,f2] [--rounds N]

--check: every feature of the champion / challenger LightGBM models is in exactly one registered group, and every
group's source is one the daily cloud pipeline has (CLAUDE.md rule 7). Exit 1 otherwise.

--evaluate: blocked time-series CV on the last 4 monthly folds (train on everything before the month, 1-day
embargo). The group is tested as an addition to the rest of the model: for a registered group, model without it vs
with it; with --candidate, the current features vs + the candidate columns (they must exist in the training frame).
Accepted only if the mean loss is lower with the group in >= 3 of 4 folds AND a game-clustered paired bootstrap of
the pooled fold rows gives p < 0.05. The result is appended to the registry's evaluations (and a candidate's status
set to accepted / rejected); a model change still needs a retrain and the user's go.
"""
from __future__ import annotations

import argparse
import datetime as dt
import logging
import sys

import numpy as np

from scripts import learning_common as lc

SOURCES = {"espn_box", "espn_schedule", "espn_lines", "injury_report", "bios"}
log = logging.getLogger("feature_registry")


def model_features() -> dict[str, list[str]]:
    from scripts import minutes_model as mm
    from scripts.rates_model import build_feats
    return {"minutes": mm.BASE + mm.SPREAD, "rates": build_feats()}


def check(reg: dict) -> list[str]:
    errs = []
    for model, feats in model_features().items():
        groups = reg["models"][model]["groups"]
        owner: dict[str, list[str]] = {}
        for g, v in groups.items():
            if v["source"] not in SOURCES:
                errs.append(f"{model}.{g}: source {v['source']} is not available to the daily pipeline")
            for f in v["features"]:
                owner.setdefault(f, []).append(g)
        for f in feats:
            if f not in owner:
                errs.append(f"{model}: feature {f} is in no group")
            elif len(owner[f]) > 1:
                errs.append(f"{model}: feature {f} is in {owner[f]}")
            elif groups[owner[f][0]]["status"] not in ("accepted", "drop_candidate"):
                errs.append(f"{model}: feature {f} is in the model but its group is {groups[owner[f][0]]['status']}")
        for f in owner:
            if f not in feats:
                errs.append(f"{model}: registered feature {f} is not in the model")
    return errs


def evaluate(model: str, group: str, candidate: list[str] | None, rounds: int | None) -> dict:
    reg = lc.registry()
    t = lc.task(model, rounds)
    if candidate:
        missing = [c for c in candidate if c not in t.d]
        if missing:
            raise SystemExit(f"candidate columns not in the {model} frame: {missing}")
        without, with_ = t.feats, t.feats + [c for c in candidate if c not in t.feats]
    else:
        gf = lc.group_features(reg, model, group)
        without, with_ = [f for f in t.feats if f not in gf], t.feats
    months = lc.monthly_folds(t.d["game_date"], t.graded)
    folds, deltas, games = [], [], []
    for m in months:
        tr, te = lc.fold_masks(t.d, m, t.train, t.graded)
        rows = t.d[te]
        a = t.loss(rows, t.fit(t.d[tr], with_))
        b = t.loss(rows, t.fit(t.d[tr], without))
        folds.append({"month": m, "n": int(len(rows)), "loss_with": float(a.mean()), "loss_without": float(b.mean()),
                      "delta": float(a.mean() - b.mean())})
        deltas.append(a - b)
        games.append(rows["game_id"].to_numpy())
        log.info("%s %s: with %.4f without %.4f", group, m, a.mean(), b.mean())
    delta, gm = np.concatenate(deltas), np.concatenate(games)
    p = lc.paired_bootstrap(delta, gm)
    better = sum(f["delta"] < 0 for f in folds)
    acc = reg["acceptance"]
    ok = better >= acc["min_folds_better"] and p < acc["alpha"]
    return {"date": dt.date.today().isoformat(), "model": model, "group": group, "candidate": candidate or None,
            "folds": folds, "folds_better": better, "mean_delta": float(delta.mean()), "p_value": p,
            "accepted": bool(ok), "rounds": t.meta["rounds"]}


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--check", action="store_true")
    ap.add_argument("--evaluate")
    ap.add_argument("--model", default="minutes", choices=["minutes", "rates"])
    ap.add_argument("--candidate", help="comma list of new columns (a challenger group)")
    ap.add_argument("--rounds", type=int)
    args = ap.parse_args()
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")
    reg = lc.registry()
    if args.check or not args.evaluate:
        errs = check(reg)
        print("\n".join(errs) if errs else "feature registry OK: every model feature is in exactly one accepted group")
        sys.exit(1 if errs else 0)
    r = evaluate(args.model, args.evaluate, args.candidate.split(",") if args.candidate else None, args.rounds)
    reg = lc.registry()
    reg["evaluations"].append(r)
    if args.candidate:
        reg["models"][args.model]["groups"][args.evaluate] = {
            "features": args.candidate.split(","), "source": "UNSET (fill in before acceptance)",
            "status": "candidate_accepted" if r["accepted"] else "rejected"}
    lc.save_registry(reg)
    print(f"| month | n | loss with | loss without | delta |\n|---|---|---|---|---|")
    for f in r["folds"]:
        print(f"| {f['month']} | {f['n']:,} | {f['loss_with']:.4f} | {f['loss_without']:.4f} | {f['delta']:+.4f} |")
    print(f"\n{args.model}.{args.evaluate}: better in {r['folds_better']}/4 folds, mean delta {r['mean_delta']:+.5f}, "
          f"bootstrap p {r['p_value']:.3f} -> {'ACCEPT' if r['accepted'] else 'REJECT'}")


if __name__ == "__main__":
    main()
