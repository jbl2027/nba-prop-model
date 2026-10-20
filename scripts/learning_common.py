"""Shared pieces of the home-PC learning-loop jobs (spec 8.3 / 8.4): monthly folds, losses, game-clustered paired
bootstrap and the two LightGBM model families (M6 minutes, M7 rates). Used by scripts/feature_registry.py,
scripts/feature_audit.py and scripts/monthly_retrain.py. Needs the local backfill (and, in season, the synced
current season: synced by scripts/monthly_retrain.py, picked up below)."""
from __future__ import annotations

import json
import os
from dataclasses import dataclass, field
from pathlib import Path
from typing import Callable

import numpy as np
import pandas as pd

ROOT = Path(__file__).resolve().parents[1]
REGISTRY = ROOT / "reference" / "feature_registry.json"
MIN_FOLD_ROWS = 2000
BASE = ["2021-22", "2022-23", "2023-24", "2024-25", "2025-26"]
# registry evaluations and audits use every synced in-season folder (scripts/monthly_retrain.py --sync-only) so the
# last 4 monthly folds are current; set before scripts.run_baseline is imported
if "NBAPROPS_EXTRA_SEASONS" not in os.environ:
    extra = sorted(p.name for p in (ROOT / "data" / "processed").glob("20??-??")
                   if p.name not in BASE and (p / "injury_asof.parquet").exists() and (p / "games.parquet").exists())
    os.environ["NBAPROPS_EXTRA_SEASONS"] = ",".join(extra)


def registry() -> dict:
    return json.loads(REGISTRY.read_text())


def save_registry(reg: dict) -> None:
    REGISTRY.write_text(json.dumps(reg, indent=1) + "\n")


def monthly_folds(dates: pd.Series, graded: pd.Series, n: int = 4, min_rows: int = MIN_FOLD_ROWS) -> list[str]:
    """The last n calendar months (YYYY-MM) with >= min_rows graded rows."""
    m = pd.to_datetime(dates).dt.strftime("%Y-%m")[graded.to_numpy()]
    counts = m.value_counts()
    return sorted(counts[counts >= min_rows].index)[-n:]


def fold_masks(d: pd.DataFrame, month: str, train_rows: pd.Series, graded: pd.Series) -> tuple[pd.Series, pd.Series]:
    """Train: rows before the month with a 1-day embargo; test: graded rows of the month."""
    gd = pd.to_datetime(d["game_date"])
    start = pd.Timestamp(f"{month}-01")
    end = start + pd.offsets.MonthBegin(1)
    return train_rows & (gd < start - pd.Timedelta(days=1)), graded & (gd >= start) & (gd < end)


def paired_bootstrap(delta: np.ndarray, games: np.ndarray, n_boot: int = 2000, seed: int = 7) -> float:
    """P(mean delta >= 0) under game-clustered resampling (delta < 0 = the variant is better)."""
    uniq, inv = np.unique(games, return_inverse=True)
    s, c = np.bincount(inv, delta), np.bincount(inv)
    rng = np.random.default_rng(seed)
    w = np.stack([np.bincount(rng.integers(0, len(uniq), len(uniq)), minlength=len(uniq)) for _ in range(n_boot)])
    return float(np.mean((w @ s) / (w @ c) >= 0))


@dataclass
class Task:
    """A model family: frame, masks, feature list, fit(train, feats) -> predictor, loss(test, predictor) -> per row."""
    name: str
    d: pd.DataFrame
    train: pd.Series
    graded: pd.Series
    feats: list[str]
    fit: Callable
    loss: Callable
    meta: dict = field(default_factory=dict)


def minutes_task(rounds: int) -> Task:
    from scripts import minutes_model as mm
    d = mm.build()
    feats = mm.BASE + mm.SPREAD

    def fit(tr: pd.DataFrame, f: list[str]):
        return {q: mm.fit_q(tr, tr["min"], f, q, rounds) for q in mm.QUANTS}, f

    def loss(te: pd.DataFrame, model, X: pd.DataFrame | None = None) -> np.ndarray:
        models, f = model
        X = te[f] if X is None else X[f]
        y = te["min"].to_numpy(float)
        out = np.zeros(len(te))
        for q, b in models.items():
            p = b.predict(X)
            out += np.where(y >= p, q * (y - p), (1 - q) * (p - y))
        return out / len(models)
    return Task("minutes", d, mm.train_rows(d), mm.graded(d), feats, fit, loss, {"rounds": rounds})


def rates_task(rounds: int) -> Task:
    from scripts import minutes_model as mm
    from scripts import rates_model as rm
    d, feats = rm.cached_build()
    choice = json.loads((ROOT / "reference" / "rates_model.json").read_text())["choice"]
    comps = [c for c in rm.COMP if choice[c]["lambda"] > 0]
    train = mm.train_rows(d) & d["proj_min"].notna()
    graded = mm.graded(d) & d["proj_min"].notna()

    def fit(tr: pd.DataFrame, f: list[str]):
        return {c: rm.fit(tr, f, c, rounds, choice[c]["objective"]) for c in comps}, f

    def loss(te: pd.DataFrame, model, X: pd.DataFrame | None = None) -> np.ndarray:
        models, f = model
        X = te[f] if X is None else X[f]
        m = te["min"].to_numpy(float)
        out = np.zeros(len(te))
        for c in comps:
            lam = choice[c]["lambda"]
            base = te[f"r_{c}"].fillna(0).to_numpy()
            act = te[f"act_{c}"].to_numpy(float)
            rate = (1 - lam) * base + lam * np.clip(models[c].predict(X), 0, None)
            # each component scaled by the structural rate's MAE in these rows (same scale for every variant)
            out += np.abs(rate * m - act) / max(float(np.mean(np.abs(base * m - act))), 1e-9)
        return out / len(comps)
    return Task("rates", d, train, graded, feats, fit, loss, {"rounds": rounds, "components": comps})


def task(name: str, rounds: int | None = None) -> Task:
    return {"minutes": minutes_task, "rates": rates_task}[name](rounds or {"minutes": 500, "rates": 300}[name])


def group_features(reg: dict, model: str, group: str) -> list[str]:
    g = reg["models"][model]["groups"].get(group)
    if g is None:
        raise SystemExit(f"unknown group {model}.{group}; known: {sorted(reg['models'][model]['groups'])}")
    return g["features"]
