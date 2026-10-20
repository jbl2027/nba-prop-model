"""Milestone 7: LightGBM per-minute component rate models on Milestone 6 minutes, vs the tuned structural baseline.

    python -m scripts.rates_model          (phase2 venv: lightgbm)

Components (per minute): fg2a fg2m fg3a fg3m fta ftm oreb dreb ast stl blk tov; PTS = 2 FG2M + 3 FG3M + FTM, combos
summed. One LightGBM (L2, weight = minutes) per component, target = actual count / minutes on games played.
Features: the tuned structural estimates of every component rate and percentage (k/h from
reference/structural_tuned.json), minutes/role (structural minutes, dm5, start rate, share of 240, teammates'
expected minutes), teammate-out redistribution (nbaprops/rates.py, spec Section 3), team pace / opponent
defense and offense (spec Section 4), rest/travel/time zone/altitude, spread and implied team total, home,
position, age, month, experience, team change, return from injury, own report status. ESPN box-score
components only. Walk-forward as Milestone 6: 2022-23 validation (fit 2021-22) sets nothing but is reported;
each test season fit on all earlier seasons with rounds from early stopping on its last training season x1.1.

Compared on 2023-24 / 2024-25 / 2025-26 (graded like run_baseline: min >= 1, an earlier game that season, DQ out):
  tuned structural          structural minutes x tuned structural rates (the baseline to beat)
  M6 x structural           Milestone 6 minutes (walk-forward, data/processed/minutes_walkforward.parquet) x tuned rates
  M7                        Milestone 6 minutes x LightGBM rates
Writes reports/m7_rates.md.
"""
from __future__ import annotations

import json
import logging
from pathlib import Path

import lightgbm as lgb
import numpy as np
import pandas as pd

from nbaprops import rates as rt
from nbaprops import structural as st
from scripts import minutes_model as mm
from scripts.run_baseline import BASE_SEASONS, LABEL, OUT, SEASONS, load

log = logging.getLogger("rates")
ROOT = Path(__file__).resolve().parents[1]
TESTS = ["2023-24", "2024-25", "2025-26"]
COMP = ["fg2a", "fg2m", "fg3a", "fg3m", "fta", "ftm", "oreb", "dreb", "ast", "stl", "blk", "tov"]
STATS = ["pts", "reb", "ast", "fg3m", "stl", "blk", "tov", "pra", "pr", "pa", "ra"]
TARGETS = {"pts": 4.45, "reb": 1.84, "ast": 1.30, "fg3m": 0.84}
BUCKETS = [("all", None, None), ("< 15", 0, 15), ("15-24", 15, 24), ("24-32", 24, 32), ("32+", 32, 99), ("24+", 24, 99)]
PARAMS = {"objective": "regression", "learning_rate": 0.05, "num_leaves": 63, "min_data_in_leaf": 200,
          "feature_fraction": 0.8, "bagging_fraction": 0.8, "bagging_freq": 1, "verbose": -1, "seed": 7}


def build() -> tuple[pd.DataFrame, list[str]]:
    tuned = json.loads((ROOT / "reference" / "structural_tuned.json").read_text())
    d = mm.build(tuned["k_scale"], tuned["h_scale"], keep_proj=True)
    pm = d["proj_min"].where(d["proj_min"] > 0)
    for c in COMP:
        d[f"r_{c}"] = d[f"proj_{c}"] / pm
    d["r_usg"] = d["r_fg2a"] + d["r_fg3a"] + 0.44 * d["r_fta"] + d["r_tov"]
    d["r_reb"] = d["r_oreb"] + d["r_dreb"]
    red = rt.redistribution(d)
    d = d.merge(red, on=["game_id", "team", "player_key"], how="left")
    games, tg = load("games"), load("team_games")
    d = d.merge(rt.team_features(tg, games), on=["game_id", "team"], how="left")
    ctx = pd.concat([pd.read_parquet(OUT / s / "team_context.parquet") for s in SEASONS])
    ctx = ctx[["game_id", "team", "travel_km", "tz_shift_h", "high_altitude_visit", "rest_diff"]]
    d = d.merge(ctx, on=["game_id", "team"], how="left")
    d["high_altitude_visit"] = d["high_altitude_visit"].astype(float)
    return d, build_feats()


def build_feats() -> list[str]:
    return ([f"r_{c}" for c in COMP] + ["r_usg", "r_reb", "proj_fg2_pct", "proj_fg3_pct", "proj_ft_pct"]
             + ["proj_min", "dm5", "dm15", "dstart", "share240", "mates_exp", "vac_out", "vac_qd", "pf_rate"]
             + ["out_usage_sum", "out_ast_share", "out_reb_share", "top_usage_out", "usage_gain", "ast_gain", "reb_gain"]
             + ["pace_team", "pace_opp", "poss_game", "opp_d_tov", "opp_d_ftr", "opp_d_3par", "opp_d_ast", "opp_d_orb",
                "opp_d_blk", "opp_d_ppp", "opp_f_orb", "opp_f_miss"]
             + ["b2b", "days_rest", "games_last_7d", "travel_km", "tz_shift_h", "high_altitude_visit", "rest_diff",
                "team_spread", "abs_spread", "team_total", "is_home", "pos", "age", "month", "n_hist", "n_season",
                "tc_games", "team_changer", "games_since_return", "status_code", "playoffs"])


def cached_build() -> tuple[pd.DataFrame, list[str]]:
    """build(), cached in data/processed/m7_frame.parquet: rebuilt when a backfill input or the feature code is newer."""
    path = OUT / ("m7_frame.parquet" if SEASONS == BASE_SEASONS else f"m7_frame_{'_'.join(SEASONS[len(BASE_SEASONS):])}.parquet")
    src = [p for p in OUT.rglob("*.parquet") if not p.name.startswith("m7_frame") and "walkforward" not in p.name]
    src += [ROOT / "nbaprops" / f for f in ("minutes.py", "rates.py", "structural.py", "availability.py")]
    if path.exists() and path.stat().st_mtime > max(p.stat().st_mtime for p in src):
        return pd.read_parquet(path), build_feats()
    d, feats = build()
    d.to_parquet(path, index=False)
    return d, feats


LAMBDAS = [0.0, 0.25, 0.5, 0.75, 1.0]


def fit(tr: pd.DataFrame, feats: list[str], comp: str, rounds: int, objective: str = "regression") -> lgb.Booster:
    y = tr[f"act_{comp}"] / tr["min"]
    return lgb.train({**PARAMS, "objective": objective}, lgb.Dataset(tr[feats], y, weight=tr["min"]), num_boost_round=rounds)


def rounds_for(tr: pd.DataFrame, va: pd.DataFrame, feats: list[str], comp: str, objective: str = "regression") -> int:
    b = lgb.train({**PARAMS, "objective": objective}, lgb.Dataset(tr[feats], tr[f"act_{comp}"] / tr["min"], weight=tr["min"]), num_boost_round=3000,
                  valid_sets=[lgb.Dataset(va[feats], va[f"act_{comp}"] / va["min"], weight=va["min"])],
                  callbacks=[lgb.early_stopping(100, verbose=False)])
    return int(b.best_iteration)


def stats_from(counts: dict[str, np.ndarray]) -> dict[str, np.ndarray]:
    c = counts
    out = {"pts": 2 * c["fg2m"] + 3 * c["fg3m"] + c["ftm"], "reb": c["oreb"] + c["dreb"], "ast": c["ast"],
           "fg3m": c["fg3m"], "stl": c["stl"], "blk": c["blk"], "tov": c["tov"]}
    out.update(pra=out["pts"] + out["reb"] + out["ast"], pr=out["pts"] + out["reb"], pa=out["pts"] + out["ast"],
               ra=out["reb"] + out["ast"])
    return out


def main() -> None:
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")
    d, feats = cached_build()
    trn = mm.train_rows(d) & d["proj_min"].notna()
    wf = pd.read_parquet(OUT / "minutes_walkforward.parquet")[["game_id", "player_key", "m6_min"]]
    d = d.merge(wf, on=["game_id", "player_key"], how="left")
    act = stats_from({c: d[f"act_{c}"].to_numpy(float) for c in COMP})
    # validation 2022-23 (fit 2021-22): per component objective and blend weight toward the structural rate,
    # scored by the component's count MAE with structural minutes (M6 validation minutes are not used here)
    tr, va = d[trn & (d["season"] == "2021-22")], d[mm.graded(d) & (d["season"] == "2022-23")]
    choice, vrows = {}, []
    for c in COMP:
        base = va[f"r_{c}"].fillna(0).to_numpy()
        best = None
        for obj in ("regression", "poisson"):
            r = rounds_for(tr, d[trn & (d["season"] == "2022-23")], feats, c, obj)
            pr = np.clip(fit(tr, feats, c, r, obj).predict(va[feats]), 0, None)
            for lam in LAMBDAS:
                e = float(np.mean(np.abs(((1 - lam) * base + lam * pr) * va["proj_min"] - va[f"act_{c}"])))
                vrows.append({"comp": c, "objective": obj, "lambda": lam, "mae": e})
                if best is None or e < best[0] - 1e-9:
                    best = (e, obj, lam)
        choice[c] = {"objective": best[1], "lambda": best[2]}
        log.info("validation %s -> %s", c, choice[c])
    (ROOT / "reference" / "rates_model.json").write_text(json.dumps({
        "note": "Milestone 7 per-component choice on 2022-23 validation (reports/m7_rates.md); rate = (1 - lambda) x "
                "tuned structural + lambda x LightGBM", "choice": choice}, indent=1))
    rows, rounds_log = [], {}
    for s in TESTS:
        tr = d[trn & (d["season"] < s)]
        prev = max(x for x in SEASONS if x < s)
        te = d[mm.graded(d) & (d["season"] == s) & d["m6_min"].notna()]
        rate_pred = {}
        for c in COMP:
            obj, lam = choice[c]["objective"], choice[c]["lambda"]
            base = te[f"r_{c}"].fillna(0).to_numpy()
            if lam == 0:
                rate_pred[c] = base
                continue
            r = int(rounds_for(tr[tr["season"] < prev], tr[tr["season"] == prev], feats, c, obj) * 1.1)
            rounds_log.setdefault(s, {})[c] = r
            rate_pred[c] = (1 - lam) * base + lam * np.clip(fit(tr, feats, c, r, obj).predict(te[feats]), 0, None)
            log.info("%s %s rounds %d", s, c, r)
        m6 = te["m6_min"].clip(lower=0).to_numpy()
        methods = {
            "tuned structural": stats_from({c: te[f"proj_{c}"].to_numpy(float) for c in COMP}),
            "M6 x structural": stats_from({c: te[f"r_{c}"].fillna(0).to_numpy() * m6 for c in COMP}),
            "M7 (M6 x LightGBM rates)": stats_from({c: rate_pred[c] * m6 for c in COMP}),
        }
        a = {k: v[te.index.to_numpy()] for k, v in act.items()}
        pmin = te["proj_min"].to_numpy()
        for bname, lo, hi in BUCKETS:
            m = np.ones(len(te), bool) if lo is None else (pmin >= lo) & (pmin < hi)
            for meth, pr in methods.items():
                rows.append({"season": s, "bucket": bname, "method": meth, "n": int(m.sum()),
                             **{x: float(np.mean(np.abs(pr[x][m] - a[x][m]))) for x in STATS}})
    t = pd.DataFrame(rows)

    md = ["# Milestone 7: LightGBM component rates on Milestone 6 minutes", "",
          "MAE; lower is better. Baseline to beat = tuned structural (structural minutes x tuned structural rates). "
          "Minutes buckets = structural projected minutes. Each test season fit on all earlier seasons; rounds per "
          f"component by early stopping on the last training season x1.1: {json.dumps(rounds_log)}", "",
          "## Validation 2022-23 (fit 2021-22): per component objective and blend toward the structural rate", "",
          "M7 rate = (1 - lambda) x tuned structural rate + lambda x LightGBM rate; lambda = 0 keeps the structural "
          "rate. Chosen by the component's count MAE (structural minutes) on 2022-23 only.", "",
          "| component | structural (lambda 0) | best L2 | best Poisson | chosen |", "|---|---|---|---|---|"]
    vt = pd.DataFrame(vrows)
    for c in COMP:
        z = vt[vt["comp"] == c]
        b0 = z[z["lambda"] == 0]["mae"].min()
        bl = z[z["objective"] == "regression"].nsmallest(1, "mae").iloc[0]
        bp = z[z["objective"] == "poisson"].nsmallest(1, "mae").iloc[0]
        md.append(f"| {c} | {b0:.4f} | {bl.mae:.4f} (lambda {bl['lambda']:g}) | {bp.mae:.4f} (lambda {bp['lambda']:g}) | "
                  f"{choice[c]['objective']}, lambda {choice[c]['lambda']:g} |")
    md.append("")
    for s in TESTS:
        md += [f"## {s} (test), all graded player-games", "",
               "| method | n | " + " | ".join(LABEL[x] for x in STATS) + " |", "|---|---|" + "---|" * len(STATS)]
        z = t[(t["season"] == s) & (t["bucket"] == "all")]
        best = {x: z[x].min() for x in STATS}
        for r in z.itertuples(index=False):
            md.append(f"| {r.method} | {r.n:,} | " + " | ".join(
                (f"**{getattr(r, x):.3f}**" if np.isclose(getattr(r, x), best[x]) else f"{getattr(r, x):.3f}") for x in STATS) + " |")
        md += ["", f"**{s} by minutes bucket** (PTS / REB / AST / 3PM / PRA)", "",
               "| bucket | n | tuned structural | M6 x structural | M7 |", "|---|---|---|---|---|"]
        for bname, _, _ in BUCKETS[1:]:
            z = t[(t["season"] == s) & (t["bucket"] == bname)].set_index("method")
            cell = lambda mth: " / ".join(f"{z.loc[mth, x]:.2f}" for x in ("pts", "reb", "ast", "fg3m", "pra"))
            md.append(f"| {bname} | {int(z['n'].iloc[0]):,} | {cell('tuned structural')} | {cell('M6 x structural')} | "
                      f"**{cell('M7 (M6 x LightGBM rates)')}** |")
        md.append("")
    allr = t[t["bucket"] == "all"].pivot(index="season", columns="method")
    beat = {x: bool((allr[(x, "M7 (M6 x LightGBM rates)")] < allr[(x, "tuned structural")]).all()) for x in STATS}
    md += ["## Checks", "", "| stat | M7 beats tuned structural in every test season | M7 by season | spec target |",
           "|---|---|---|---|"]
    for x in STATS:
        md.append(f"| {LABEL[x]} | {'yes' if beat[x] else '**no**'} | "
                  + " / ".join(f"{allr.loc[s, (x, 'M7 (M6 x LightGBM rates)')]:.3f}" for s in TESTS)
                  + f" | {TARGETS.get(x, '')} |")
    md += ["", f"**Beats the tuned structural baseline in every test season on every stat: {'yes' if all(beat.values()) else 'no'}.**"]
    (ROOT / "reports" / "m7_rates.md").write_text("\n".join(md) + "\n", encoding="utf-8")
    t.to_csv(ROOT / "reports" / "m7_rates.csv", index=False)
    print("\n".join(md))


if __name__ == "__main__":
    main()
