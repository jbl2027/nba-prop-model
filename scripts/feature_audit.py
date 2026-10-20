"""Quarterly feature re-audit (spec 8.3), home PC. Reminded by the nightly monitor (audit_due alert after 92 days) and
the Windows task from scripts/install_reminders.ps1.

    python -m scripts.feature_audit [--models minutes,rates] [--rounds N]

For each model, the last 4 monthly folds (in season: run scripts.monthly_retrain --sync-only first so the current
season is included): fit on everything before the month (1-day embargo, all registered features), then for every
accepted group shuffle its columns jointly within the month and measure delta loss = permuted - actual (loss as in
the registry). A group whose mean delta over the folds is <= 0 no longer lowers the loss -> status drop_candidate
(nothing is removed automatically: removal is a retrain plus the user's go). Writes reports/feature_audit_<date>.md
and the registry's last_audit / per-group audit results.
"""
from __future__ import annotations

import argparse
import datetime as dt
import logging

import numpy as np

from scripts import learning_common as lc

log = logging.getLogger("feature_audit")


def audit(model: str, rounds: int | None, seed: int = 11) -> tuple[dict, list[str]]:
    reg = lc.registry()
    t = lc.task(model, rounds)
    groups = {g: v["features"] for g, v in reg["models"][model]["groups"].items() if v["status"] in ("accepted", "drop_candidate")}
    months = lc.monthly_folds(t.d["game_date"], t.graded)
    res = {g: [] for g in groups}
    rng = np.random.default_rng(seed)
    for m in months:
        tr, te = lc.fold_masks(t.d, m, t.train, t.graded)
        rows = t.d[te].reset_index(drop=True)
        fitted = t.fit(t.d[tr], t.feats)
        base = t.loss(rows, fitted).mean()
        for g, cols in groups.items():
            X = rows[t.feats].copy()
            perm = rng.permutation(len(X))
            X[cols] = X[cols].to_numpy()[perm]
            res[g].append(float(t.loss(rows, fitted, X).mean() - base))
        log.info("%s %s done (base loss %.4f)", model, m, base)
    out = {g: {"deltas": v, "mean_delta": float(np.mean(v)), "keep": bool(np.mean(v) > 0)} for g, v in res.items()}
    md = [f"## {model} (folds {', '.join(months)}; loss rises when a group is shuffled = it still helps)", "",
          "| group | features | " + " | ".join(months) + " | mean | verdict |", "|---|---|" + "---|" * (len(months) + 2)]
    for g, r in sorted(out.items(), key=lambda kv: -kv[1]["mean_delta"]):
        md.append(f"| {g} | {len(groups[g])} | " + " | ".join(f"{x:+.4f}" for x in r["deltas"])
                  + f" | {r['mean_delta']:+.4f} | {'keep' if r['keep'] else '**drop candidate**'} |")
    return out, md


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--models", default="minutes,rates")
    ap.add_argument("--rounds", type=int)
    args = ap.parse_args()
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")
    today = dt.date.today().isoformat()
    md = [f"# Quarterly feature re-audit {today}", "", "Permutation importance on the last 4 monthly folds (spec 8.3); "
          "delta = loss with the group shuffled - actual loss. Nothing is removed automatically.", ""]
    reg = lc.registry()
    for model in args.models.split(","):
        out, lines = audit(model, args.rounds)
        md += lines + [""]
        for g, r in out.items():
            grp = reg["models"][model]["groups"][g]
            grp["audit"] = {"date": today, **r}
            grp["status"] = "accepted" if r["keep"] else "drop_candidate"
    reg["last_audit"] = today
    lc.save_registry(reg)
    path = lc.ROOT / "reports" / f"feature_audit_{today}.md"
    path.write_text("\n".join(md) + "\n", encoding="utf-8")
    print("\n".join(md))
    print(f"\nwritten {path.relative_to(lc.ROOT)}; registry updated (commit both)")


if __name__ == "__main__":
    main()
