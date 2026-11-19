"""NCAAM M2 step 1: tune the roster-continuity prior (c0, c1, c2, lam) on 2020 + 2022 (margin MAE, November shown).
    python -m scripts.ncaab_m2_tune"""
from __future__ import annotations

import itertools
import json
import sys
from concurrent.futures import ProcessPoolExecutor
from dataclasses import replace
from pathlib import Path

import numpy as np
import pandas as pd

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from nbaprops.ncaab import ratings as R  # noqa: E402

BASE = R.Params(**json.loads((ROOT / "reference" / "ncaab_m1_params.json").read_text())["params"])


def score(p: R.Params) -> dict:
    x = pd.read_parquet(ROOT / "data" / "ncaab" / "games_model.parquet")
    ro = pd.read_pickle(ROOT / "data" / "ncaab" / "roster_features.pkl")
    r = R.walk(x[x.season <= 2022], p, [2020, 2022], ro)
    r = r[r.spread.notna() & r.total_line.notna()]
    nov = r[pd.to_datetime(r.game_date).dt.month == 11]
    return {"p": {k: v for k, v in p.__dict__.items()}, "mae": float(np.abs(r.margin - r.pred_margin).mean()),
            "nov": float(np.abs(nov.margin - nov.pred_margin).mean())}


if __name__ == "__main__":
    grid = [replace(BASE, roster=True, c0=c0, c1=c1, c2=c2, lam=lam)
            for c0, c1, c2, lam in itertools.product([0.2, 0.4, 0.6], [0.3, 0.6, 1.0], [0.0, 0.5, 1.0], [4, 8])]
    with ProcessPoolExecutor(6) as ex:
        res = sorted(ex.map(score, grid), key=lambda r: r["mae"])
    for r in res[:12]:
        p = r["p"]
        print(f"{r['mae']:.3f} nov {r['nov']:.3f}  c0 {p['c0']} c1 {p['c1']} c2 {p['c2']} lam {p['lam']}")
    (ROOT / "data" / "ncaab" / "m2_roster_grid.json").write_text(json.dumps(res, default=float))
