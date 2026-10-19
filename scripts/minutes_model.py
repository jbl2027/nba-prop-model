"""Milestone 6: two-stage minutes model (spec Section 2) vs the structural minutes.

    python -m scripts.minutes_model          (phase2 venv: needs lightgbm)

Stage A  P(plays): Milestone 5 logistic for players on the as-of report (walk-forward coefficients from
         reference/pplay_model.json; placeholder table for 2021-22), last-10-active-games share otherwise.
Stage B  minutes | plays: LightGBM, quantile loss tau = 0.5 (point: minimizes MAE) with tau = 0.1 / 0.9
         companions, features in nbaprops/minutes.py, trained on games played (min >= 1).
Blowouts: margin ~ Normal(-spread, sigma) with sigma checked on our data (user: ~14, spec 12), and a
         minutes-loss curve f(role, |margin|) = mean minutes residual of a spread-free model by realized |margin|
         bin, fitted out-of-sample on 2022-23 (model trained on 2021-22) = "learned from 2021-23 box scores".
         Variant A: LightGBM with spread features. Variant B: spread-free LightGBM + E[f(|margin|)].
Return from injury: empirical ramp (median minutes / pre-absence dm15 by games since return, 10+ missed)
         from 2021-23; tested as a cap on the median (spec rec 4), kept only if it helps on 2022-23.
Design choices (variant, cap, rounds) on 2022-23 validation (fit 2021-22). Tests: 2023-24 / 2024-25 /
2025-26, each fit on all earlier seasons, graded like run_baseline (min >= 1, earlier game that season).
Target: minutes MAE <= 4.6 on all graded games and better than the structural minutes.
Writes reports/m6_minutes.md and reference/minutes_model.json (ramp, curve, sigma, chosen variant).
"""
from __future__ import annotations

import json
import logging
import math
from pathlib import Path

import lightgbm as lgb
import numpy as np
import pandas as pd

from nbaprops import availability as av
from nbaprops import minutes as mn
from nbaprops import structural as st
from scripts.run_baseline import OUT, PARAMS, SEASONS, load

log = logging.getLogger("minutes")
ROOT = Path(__file__).resolve().parents[1]
TESTS = ["2023-24", "2024-25", "2025-26"]
STATUSES = ["Available", "Probable", "Questionable", "Doubtful", "Out"]
BASE = ["dm2", "dm5", "dm15", "dstart", "min_l1", "min_l3", "pf_rate", "days_off", "since_dnp", "dnp10", "pre_inj",
        "proj_min", "n_season", "n_hist", "games_since_return", "games_missed", "tc_games", "team_changer",
        "vac_out", "vac_qd", "vac_G", "vac_F", "vac_C", "b2b", "days_rest", "games_last_7d", "age", "month",
        "is_home", "pos", "status_code", "playoffs", "mates_exp", "share240"]
SPREAD = ["team_spread", "abs_spread", "team_total"]
QUANTS = (0.1, 0.5, 0.9)
MARGIN_BINS = [0, 5, 10, 15, 20, 25, 100]
ROLE_BINS = [0, 15, 24, 30, 60]


# ------------------------------------------------------------------ data
def build() -> pd.DataFrame:
    params = json.loads(PARAMS.read_text())
    games, pg = load("games"), load("player_games")
    players = pd.read_parquet(OUT / "players.parquet")
    rep = pd.concat([pd.read_parquet(OUT / s / "injury_asof.parquet") for s in SEASONS], ignore_index=True)
    rep = rep[rep["player"].notna()].dropna(subset=["nba_player_id"]).drop_duplicates(["game_id", "nba_player_id"])
    rep["nba_player_id"] = rep["nba_player_id"].astype("Int64")
    box = pg[["game_id", "nba_player_id"]].dropna().astype({"nba_player_id": "Int64"})
    extra = rep.merge(box.assign(_b=True), on=["game_id", "nba_player_id"], how="left")
    extra = extra[extra["_b"].isna()]
    extra = pd.DataFrame({"game_id": extra["game_id"], "espn_player_id": None, "nba_player_id": extra["nba_player_id"],
                          "player_name": extra["player"], "team": extra["team"], "did_not_play": True,
                          "dq_flag": False, "is_target": True})
    df = st.prepare(pd.concat([pg.assign(is_target=False), extra], ignore_index=True), games, players)
    proj = st.project(df, params["padding_minutes"], params["rookie_minutes"])
    feats = mn.player_features(df)
    share = av.appearance_share(df, games, params["appearance_prior"])
    d = pd.concat([proj[["game_id", "player_key", "nba_player_id", "team", "season", "season_type", "game_date",
                         "tip_utc", "pos_group", "proj_min", "n_season", "n_hist", "games_since_return", "games_missed",
                         "tc_games", "team_changer"]], feats, share], axis=1)
    d["min"] = df["min"].values
    d["played"] = df["played"].values
    d["listed"] = (~df["is_target"]).values
    d["dq"] = df.groupby(["game_id", "team"])["dq_flag"].transform(lambda x: x.fillna(False).astype(bool).any()).values
    d["nba_player_id"] = pd.to_numeric(d["nba_player_id"], errors="coerce").astype("Int64")
    d = d.merge(rep[["game_id", "nba_player_id", "status", "reason"]], on=["game_id", "nba_player_id"], how="left")
    tf = mn.team_features(d, rep[["game_id", "team", "nba_player_id", "status"]])
    d = d.merge(tf, on=["game_id", "team"], how="left")
    for c in ("vac_out", "vac_qd", "vac_G", "vac_F", "vac_C"):
        d[c] = d[c].fillna(0.0)
    own = mn.own_vacated(d)
    d["vac_out"] -= np.where(d["status"] == "Out", own, 0)
    d["vac_qd"] -= np.where(d["status"].notna() & (d["status"] != "Out"), own, 0)
    for p in ("G", "F", "C"):
        d[f"vac_{p}"] -= np.where(d["pos_group"] == p, own, 0)
    team_exp, own_exp = mn.crowd(d)
    d = d.merge(team_exp, on=["game_id", "team"], how="left").merge(own_exp, on=["game_id", "team", "player_key"], how="left")
    d["mates_exp"] = d["team_exp"] - d["own_exp"].fillna(0)               # teammates' expected minutes
    d["share240"] = 240 * d["dm5"] / (d["mates_exp"] + d["dm5"])          # his decayed minutes scaled to 240
    ctx = pd.concat([pd.read_parquet(OUT / s / "team_context.parquet") for s in SEASONS])[
        ["game_id", "team", "loc", "b2b", "days_rest", "games_last_7d"]]
    d = d.merge(ctx, on=["game_id", "team"], how="left")
    lines = pd.concat([pd.read_parquet(OUT / s / "game_lines.parquet") for s in SEASONS]).drop_duplicates("game_id")
    g = games[["game_id", "home", "away", "home_score", "away_score"]].merge(lines[["game_id", "spread_home", "total"]],
                                                                              on="game_id", how="left")
    d = d.merge(g, on="game_id", how="left")
    d["is_home"] = (d["team"] == d["home"]).astype(int)
    d["team_spread"] = np.where(d["is_home"] == 1, d["spread_home"], -d["spread_home"])
    d["abs_spread"] = d["team_spread"].abs()
    d["team_total"] = d["total"] / 2 - d["team_spread"] / 2
    d["margin"] = np.where(d["is_home"] == 1, d["home_score"] - d["away_score"], d["away_score"] - d["home_score"])
    bd = players.drop_duplicates("nba_player_id").set_index("nba_player_id")["birthdate"]
    d["age"] = (pd.to_datetime(d["game_date"]) - pd.to_datetime(d["nba_player_id"].map(bd))).dt.days / 365.25
    d["month"] = pd.to_datetime(d["game_date"]).dt.month
    d["pos"] = d["pos_group"].map({"G": 0, "F": 1, "C": 2})
    d["status_code"] = d["status"].map({s: i + 1 for i, s in enumerate(STATUSES)}).fillna(0)
    d["playoffs"] = (d["season_type"] != "regular").astype(int)
    d["b2b"] = d["b2b"].astype(float)
    d["team_changer"] = d["team_changer"].astype(float)
    return d


# ------------------------------------------------------------------ helpers
def graded(d: pd.DataFrame) -> pd.Series:
    return d["played"] & (d["min"] >= 1) & (d["n_season"] >= 1) & ~d["dq"]


def train_rows(d: pd.DataFrame) -> pd.Series:
    return d["played"] & (d["min"] >= 1) & ~d["dq"]


def fit_q(x: pd.DataFrame, y: pd.Series, feats: list[str], alpha: float, rounds: int) -> lgb.Booster:
    params = {"objective": "quantile", "alpha": alpha, "learning_rate": 0.05, "num_leaves": 63, "min_data_in_leaf": 100,
              "feature_fraction": 0.8, "bagging_fraction": 0.8, "bagging_freq": 1, "verbose": -1, "seed": 7}
    return lgb.train(params, lgb.Dataset(x[feats], y), num_boost_round=rounds)


def choose_rounds(tr: pd.DataFrame, va: pd.DataFrame, feats: list[str]) -> int:
    params = {"objective": "quantile", "alpha": 0.5, "learning_rate": 0.05, "num_leaves": 63, "min_data_in_leaf": 100,
              "feature_fraction": 0.8, "bagging_fraction": 0.8, "bagging_freq": 1, "verbose": -1, "seed": 7}
    b = lgb.train(params, lgb.Dataset(tr[feats], tr["min"]), num_boost_round=3000,
                  valid_sets=[lgb.Dataset(va[feats], va["min"])],
                  callbacks=[lgb.early_stopping(100, verbose=False)])
    return int(b.best_iteration)


def curve(res: pd.DataFrame) -> pd.DataFrame:
    """Mean minutes residual by role (base prediction) and realized |margin| bin."""
    r = res.assign(role=pd.cut(res["pred"], ROLE_BINS, right=False), mb=pd.cut(res["margin"].abs(), MARGIN_BINS, right=False))
    c = r.groupby(["role", "mb"], observed=False)["resid"].agg(["mean", "count"]).reset_index()
    c["mean"] = c["mean"].fillna(0.0)
    return c


def expected_adjust(x: pd.DataFrame, base: np.ndarray, cv: pd.DataFrame, sigma: float) -> np.ndarray:
    """E[f(role, |M|)] with M ~ Normal(-team_spread, sigma); no line -> 0."""
    mu = -x["team_spread"].to_numpy(float)
    role = pd.Series(pd.cut(base, ROLE_BINS, right=False)).astype(str).to_numpy()
    adj = np.zeros(len(x))
    cdf = lambda z: 0.5 * (1 + np.vectorize(math.erf)(z / math.sqrt(2)))
    for lo, hi in zip(MARGIN_BINS[:-1], MARGIN_BINS[1:]):
        # P(lo <= |M| < hi) for M ~ N(mu, sigma)
        p = (cdf((hi - mu) / sigma) - cdf((lo - mu) / sigma)) + (cdf((-lo - mu) / sigma) - cdf((-hi - mu) / sigma))
        c = cv[cv["mb"].astype(str) == str(pd.Interval(lo, hi, closed="left"))]
        f = dict(zip(c["role"].astype(str), c["mean"]))
        adj += np.nan_to_num(p) * np.array([f.get(r, 0.0) for r in role])
    return np.where(np.isnan(mu), 0.0, adj)


def ramp_table(x: pd.DataFrame) -> pd.DataFrame:
    r = x[(x["games_since_return"].notna()) & (x["games_since_return"] <= 3) & (x["pre_inj"] > 0)]
    r = r.assign(ratio=r["min"] / r["pre_inj"])
    return r.groupby("games_since_return")["ratio"].agg(["median", "mean", "count"]).reset_index()


def apply_cap(x: pd.DataFrame, pred: np.ndarray, ramp: pd.DataFrame) -> np.ndarray:
    m = x["games_since_return"].map(ramp.set_index("games_since_return")["median"])
    cap = (m * x["pre_inj"]).to_numpy(float)
    return np.where(np.isnan(cap), pred, np.minimum(pred, cap))


def mae(a, b) -> float:
    return float(np.mean(np.abs(np.asarray(a) - np.asarray(b))))


# ------------------------------------------------------------------ main
def main() -> None:
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")
    d = build()
    log.info("rows %d", len(d))
    tr_all = train_rows(d)

    # sigma of the margin around the spread (ESPN closing lines: known leak)
    gm = d.drop_duplicates(["game_id", "team"])
    gm = gm[gm["team_spread"].notna() & gm["margin"].notna() & (gm["is_home"] == 1)]
    sigma_by = {s: float((gm.loc[gm["season"] == s, "margin"] + gm.loc[gm["season"] == s, "team_spread"]).std()) for s in SEASONS}
    sigma_tune = float((gm.loc[gm["season"].isin(["2021-22", "2022-23"]), "margin"]
                        + gm.loc[gm["season"].isin(["2021-22", "2022-23"]), "team_spread"]).std())
    sigma = 14.0

    # ---- validation 2022-23 (fit on 2021-22): rounds, variant, blowout curve, ramp cap
    tr, va = d[tr_all & (d["season"] == "2021-22")], d[tr_all & (d["season"] == "2022-23")]
    feats_a, feats_b = BASE + SPREAD, BASE
    rounds = choose_rounds(tr, va, feats_a)
    log.info("rounds %d", rounds)
    ma, mb = fit_q(tr, tr["min"], feats_a, 0.5, rounds), fit_q(tr, tr["min"], feats_b, 0.5, rounds)
    vg = va[graded(va)]
    pa, pb = ma.predict(vg[feats_a]), mb.predict(vg[feats_b])
    res = pd.DataFrame({"pred": mb.predict(va[feats_b]), "resid": va["min"] - mb.predict(va[feats_b]), "margin": va["margin"]})
    cv = curve(res.dropna())
    pb_adj = pb + expected_adjust(vg, pb, cv, sigma)
    ramp = ramp_table(d[tr_all & d["season"].isin(["2021-22", "2022-23"])])
    val = {"A: LightGBM with spread": mae(pa, vg["min"]), "B: spread-free LightGBM": mae(pb, vg["min"]),
           f"B + blowout curve (sigma {sigma:g})": mae(pb_adj, vg["min"]),
           "A + return ramp cap": mae(apply_cap(vg, pa, ramp), vg["min"]),
           "structural minutes": mae(vg["proj_min"], vg["min"])}
    best = min(["A: LightGBM with spread", f"B + blowout curve (sigma {sigma:g})"], key=val.get)
    use_b = best.startswith("B")
    use_cap = val["A + return ramp cap"] < val["A: LightGBM with spread"] and not use_b
    log.info("validation %s -> %s, cap %s", val, best, use_cap)

    # ---- tests: fit on all earlier seasons
    rows, imp = [], None
    feats = feats_b if use_b else feats_a
    rounds_by = {}
    for s in TESTS:
        trs = d[tr_all & (d["season"] < s)]
        prev = max(x for x in SEASONS if x < s)                            # inner validation: last training season
        r_s = choose_rounds(trs[trs["season"] < prev], trs[trs["season"] == prev], feats)
        rounds_by[s] = r_s = int(r_s * 1.1)                                # refit on one more season of data
        te = d[(d["season"] == s)]
        tg = te[graded(te)]
        models = {q: fit_q(trs, trs["min"], feats, q, r_s) for q in QUANTS}
        p50 = models[0.5].predict(tg[feats])
        if use_b:
            p50 = p50 + expected_adjust(tg, p50, cv, sigma)
        if use_cap:
            p50 = apply_cap(tg, p50, ramp)
        lo, hi = models[0.1].predict(tg[feats]), models[0.9].predict(tg[feats])
        for bucket, m in (("all", np.ones(len(tg), bool)), ("proj 24+", (tg["proj_min"] >= 24).to_numpy()),
                          ("return from injury (games 0-2)", (tg["games_since_return"] <= 2).to_numpy()),
                          ("|spread| >= 10", (tg["abs_spread"] >= 10).to_numpy())):
            rows.append({"season": s, "bucket": bucket, "n": int(m.sum()), "structural": mae(tg["proj_min"][m], tg["min"][m]),
                         "two-stage": mae(p50[m], tg["min"][m]),
                         "cov80": float(((tg["min"][m] >= lo[m]) & (tg["min"][m] <= hi[m])).mean())})
        # stage A x B: expected minutes over every roster player (0 if he does not appear)
        te = te[~te["dq"] & te["proj_min"].notna()]
        wf = pd.read_parquet(OUT / "pplay_walkforward.parquet")           # Milestone 5 walk-forward P(play)
        pp = te[["game_id", "player_key"]].merge(wf, on=["game_id", "player_key"], how="left")["p_model"].to_numpy()
        pp = np.where(np.isnan(pp), te["app_share"].to_numpy(), pp)
        m_all = models[0.5].predict(te[feats]) + (expected_adjust(te, models[0.5].predict(te[feats]), cv, sigma) if use_b else 0)
        act = np.where(te["played"], te["min"].fillna(0), 0)
        rows.append({"season": s, "bucket": "expected minutes, all roster players (P(play) x minutes)", "n": len(te),
                     "structural": mae(pp * te["proj_min"], act), "two-stage": mae(pp * m_all, act), "cov80": np.nan})
        if s == TESTS[-1]:
            imp = pd.Series(models[0.5].feature_importance("gain"), index=feats).sort_values(ascending=False)
    t = pd.DataFrame(rows)

    md = ["# Milestone 6: two-stage minutes model", "",
          "Stage A P(plays) = Milestone 5 logistic (report-listed) / last-10-active-games share (others). Stage B "
          f"minutes | plays = LightGBM median (quantile loss), with 0.1/0.9 companions; validation model {rounds} rounds; "
          f"each test model's rounds by early stopping on its last training season (x1.1 for the refit): {rounds_by}. Each test season fit on all earlier seasons. Graded like run_baseline (min >= 1, earlier game "
          "that season, DQ excluded). MAE in minutes; lower is better.", "",
          "## Validation 2022-23 (fit on 2021-22): design choices", "", "| variant | minutes MAE |", "|---|---|"]
    md += [f"| {k}{' **(chosen)**' if k == best else ''} | {v:.3f} |" for k, v in val.items()]
    md += ["", f"Return ramp cap {'kept' if use_cap else 'not kept (no gain on validation)'}.", "",
           "## Margin vs spread (sigma check)", "", "| season | SD of (margin + team spread) |", "|---|---|"]
    md += [f"| {s} | {v:.2f} |" for s, v in sigma_by.items()]
    md += [f"| 2021-23 (tuning) | {sigma_tune:.2f} |", "", f"Simulation uses sigma = {sigma:g} (user; spec placeholder 12).",
           "", "## Blowout minutes-loss curve f(role, |margin|) (2022-23 residuals of the spread-free model)", "",
           "| role (predicted min) | " + " | ".join(f"|margin| {lo}-{hi}" for lo, hi in zip(MARGIN_BINS[:-1], MARGIN_BINS[1:])) + " |",
           "|---|" + "---|" * (len(MARGIN_BINS) - 1)]
    for role, g in cv.groupby("role", observed=False):
        md.append(f"| {role} | " + " | ".join(f"{m:+.1f} (n={n:,})" for m, n in zip(g["mean"], g["count"])) + " |")
    md += ["", "## Empirical return-from-injury ramp (missed 10+ games; minutes / pre-absence dm15, 2021-23)", "",
           "| games since return | median | mean | n |", "|---|---|---|---|"]
    md += [f"| {int(r.games_since_return)} | {r.median:.2f} | {r.mean:.2f} | {int(r.count)} |" for r in ramp.itertuples()]
    md += ["", "## Test seasons", "", "| season | set | n | structural | two-stage | 80% interval coverage |", "|---|---|---|---|---|---|"]
    for r in t.itertuples():
        md.append(f"| {r.season} | {r.bucket} | {r.n:,} | {r.structural:.3f} | **{r[5]:.3f}** | "
                  + (f"{r.cov80:.1%}" if pd.notna(r.cov80) else "") + " |")
    allr = t[t["bucket"] == "all"]
    md += ["", f"Target minutes MAE <= 4.6 on all games: **{'met' if (allr['two-stage'] <= 4.6).all() else 'not met'}** "
               f"({', '.join(f'{r.season} {r[5]:.3f}' for r in allr.itertuples())}). Beats structural in every test season: "
               f"**{'yes' if (allr['two-stage'] < allr['structural']).all() else 'no'}**.", "",
           "## Top features (2025-26 model, gain)", "", "| feature | share of gain |", "|---|---|"]
    md += [f"| {k} | {v / imp.sum():.1%} |" for k, v in imp.head(12).items()]
    (ROOT / "reports" / "m6_minutes.md").write_text("\n".join(md) + "\n", encoding="utf-8")
    (ROOT / "reference" / "minutes_model.json").write_text(json.dumps({
        "variant": best, "rounds": rounds, "features": feats, "sigma": sigma, "sigma_observed": sigma_by,
        "ramp": ramp.to_dict("records"), "ramp_cap": bool(use_cap),
        "curve": cv.assign(role=cv["role"].astype(str), mb=cv["mb"].astype(str)).to_dict("records")}, indent=1))
    print("\n".join(md))


if __name__ == "__main__":
    main()
