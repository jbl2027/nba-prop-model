"""Re-test BENCH_SCALE_DOWN on Milestone 6 minutes (before M6 goes live).

    python -m scripts.bench_scale_m6          (phase2 venv: lightgbm)

Same setup as the original test (reports/m3_stopgaps.md): active population (box-listed players), P(play) =
appearance share over his last 10 active games, teams whose expected minutes exceed 240 keep players projected
28+ fixed and the rest are scaled down (availability.scale_bench(up=False)); conditional MAE of players who
played (min >= 1), DQ team-games out. Projections = M6 minutes x tuned structural rates (the champion after the
weekend promotion). M6 minutes: 2022-23 from a model fit on 2021-22 (validation rounds of reference/minutes_model.json),
test seasons from data/processed/minutes_walkforward.parquet.
Decision on 2022-23 only (rule fixed before looking: keep if it lowers MAE on PTS, REB, AST, 3PM and PRA, the
stats the original decision rested on); 2023-24 / 2024-25 / 2025-26 reported. Writes reports/m6_bench_scale.md.
"""
from __future__ import annotations

import json
import logging

import numpy as np
import pandas as pd

from nbaprops import availability as av
from scripts import minutes_model as mm
from scripts import rates_model as rm
from scripts.run_baseline import LABEL, OUT, ROOT

log = logging.getLogger("bench_scale_m6")
SEASONS = ["2022-23", "2023-24", "2024-25", "2025-26"]
SHOW = ["min", "pts", "reb", "ast", "fg3m", "stl", "blk", "tov", "pra"]
RULE = ["pts", "reb", "ast", "fg3m", "pra"]


def projections(d: pd.DataFrame, minutes: pd.Series) -> pd.DataFrame:
    p = d[["game_id", "team", "app_share", "min_high"]].copy()
    p["proj_min"] = minutes.clip(lower=0)
    for c in rm.COMP:
        p[f"proj_{c}"] = d[f"r_{c}"].fillna(0) * p["proj_min"]
    p["proj_pts"] = 2 * p["proj_fg2m"] + 3 * p["proj_fg3m"] + p["proj_ftm"]
    p["proj_reb"] = p["proj_oreb"] + p["proj_dreb"]
    return p


def stats(p: pd.DataFrame) -> dict[str, np.ndarray]:
    o = {s: p[f"proj_{s}"].to_numpy() for s in ("min", "pts", "reb", "ast", "fg3m", "stl", "blk", "tov")}
    o["pra"] = o["pts"] + o["reb"] + o["ast"]
    return o


def main() -> None:
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")
    full, _ = rm.cached_build()
    d = full[full["listed"] & ~full["dq"] & full["proj_min"].notna() & full["season"].isin(SEASONS)].copy()
    d["min_high"] = np.nan
    d["appeared"] = d["played"] & (d["min"] >= 1)
    act = {"min": d["min"].where(d["appeared"], 0).to_numpy()}
    for c in ("pts", "reb", "ast", "fg3m", "stl", "blk", "tov"):
        if c == "pts":
            v = 2 * d["act_fg2m"] + 3 * d["act_fg3m"] + d["act_ftm"]
        elif c == "reb":
            v = d["act_oreb"] + d["act_dreb"]
        else:
            v = d[f"act_{c}"]
        act[c] = v.to_numpy(float)
    act["pra"] = act["pts"] + act["reb"] + act["ast"]

    # M6 minutes: 2022-23 validation fit on 2021-22; tests from the walk-forward file
    meta = json.loads((ROOT / "reference" / "minutes_model.json").read_text())
    tr = full[mm.train_rows(full) & (full["season"] == "2021-22")]
    m = mm.fit_q(tr, tr["min"], meta["features"], 0.5, meta["rounds"])
    va = d["season"] == "2022-23"
    m6 = pd.Series(np.nan, index=d.index)
    m6[va] = m.predict(d.loc[va, meta["features"]])
    wf = pd.read_parquet(OUT / "minutes_walkforward.parquet")[["game_id", "player_key", "m6_min"]]
    t = d[["game_id", "player_key"]].merge(wf, on=["game_id", "player_key"], how="left")["m6_min"].to_numpy()
    m6[~va] = t[~va.to_numpy()]
    d = d[m6.notna()]
    m6 = m6[d.index]

    rows = []
    for s in SEASONS:
        x = d[d["season"] == s]
        base = projections(x, m6[x.index])
        down = av.scale_bench(base.assign(p_play=base["app_share"]), up=False)
        ap = x["appeared"].to_numpy()
        big = (base["proj_min"] >= 24).to_numpy()
        idx = d.index.get_indexer(x.index)
        for name, p in (("no scaling", base), ("28+ fixed, others scaled DOWN only", down)):
            st_ = stats(p)
            for bucket, msk in (("all who played", ap), ("projected 24+ (M6, unscaled)", ap & big)):
                rows.append({"season": s, "bucket": bucket, "variant": name, "n": int(msk.sum()),
                             **{k: float(np.mean(np.abs(st_[k][msk] - act[k][idx][msk]))) for k in SHOW}})
        sc = down.groupby(["game_id", "team"])["min_scale"].min()
        rows.append({"season": s, "bucket": "share of team-games scaled", "variant": "", "n": len(sc),
                     "min": float((sc < 0.999).mean())})
    t = pd.DataFrame(rows)
    v = t[(t["season"] == "2022-23") & (t["bucket"] == "all who played")].set_index("variant")
    helps = all(v.loc["28+ fixed, others scaled DOWN only", k] < v.loc["no scaling", k] for k in RULE)

    md = ["# BENCH_SCALE_DOWN on Milestone 6 minutes", "",
          "Conditional MAE of players who played (active population, P(play) = active-games share, M6 minutes x "
          "tuned structural rates). Rule (fixed in advance, 2022-23 only): keep if scaling lowers PTS, REB, AST, 3PM "
          "and PRA MAE.", ""]
    for s in SEASONS:
        z = t[t["season"] == s]
        sh = z[z["bucket"] == "share of team-games scaled"]["min"].iloc[0]
        for b in ("all who played", "projected 24+ (M6, unscaled)"):
            zz = z[z["bucket"] == b]
            best = {k: zz[k].min() for k in SHOW}
            md += [f"**{s}{' (validation: decides)' if s == '2022-23' else ' (test)'}, {b}**"
                   + (f" ({sh:.1%} of team-games scaled)" if b == "all who played" else ""), "",
                   "| variant | n | " + " | ".join(LABEL[k] for k in SHOW) + " |", "|---|---|" + "---|" * len(SHOW)]
            for r in zz.itertuples(index=False):
                md.append(f"| {r.variant} | {r.n:,} | " + " | ".join(
                    (f"**{getattr(r, k):.3f}**" if np.isclose(getattr(r, k), best[k]) else f"{getattr(r, k):.3f}")
                    for k in SHOW) + " |")
            md.append("")
    no, dn = v.loc["no scaling"], v.loc["28+ fixed, others scaled DOWN only"]
    md.append(f"**Decision: {'keep BENCH_SCALE_DOWN on with M6 minutes' if helps else 'turn BENCH_SCALE_DOWN off when M6 minutes go live'}** "
              f"(2022-23: {', '.join(f'{LABEL[k]} {no[k]:.3f} -> {dn[k]:.3f}' for k in RULE)}).")
    (ROOT / "reports" / "m6_bench_scale.md").write_text("\n".join(md) + "\n", encoding="utf-8")
    print("\n".join(md))


if __name__ == "__main__":
    main()
