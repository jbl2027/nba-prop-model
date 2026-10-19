"""Milestone 5: injury status -> P(play) logistic table (spec Section 3), walk-forward, vs the placeholders.

    python -m scripts.pplay_model

Population per (game, team): every player ESPN listed in the box (played or DNP) plus every player on the
as-of injury report (last report <= tip - 60 min, scripts/injury_backfill.py) matched to an NBA id. Team-games
that failed the data quality gate are excluded. Outcome: appeared (min > 0).

Listed players: logistic model with, per status (Available, Probable, Questionable, Doubtful, Out),
an intercept plus effects of
  - prior-10-game mpg >= 20 (mean minutes of his last 10 games played, any season, before this game)
  - reason: rest/load management ("Rest", "Injury Management") vs injury vs other (G League, not with team,
    personal, suspension, ...; the spec names only the first two, "other" is almost always Out)
  - days since this status was first listed (same status on consecutive team games): 0, 1-2, 3-6, 7+
Fit by Newton/IRLS with a small ridge penalty (numpy; no sklearn here). Refreshed each season: the model for
test season S is fit on every earlier season (2023-24 on 2021-23, 2024-25 on 2021-24, 2025-26 on 2021-25).
Not listed: the live "last 10 active games" appearance share (nbaprops/availability.py) in both systems.

Scored on 2023-24, 2024-25, 2025-26 separately: Brier, and expected-value MAE of P(play) x structural
projection (default k/h, as live) vs actual (0 when he did not appear) for PTS and PRA.
Writes reports/m5_pplay.md and reference/pplay_model.json (fit on 2021-26, for use from 2026-27).
"""
from __future__ import annotations

import json
from pathlib import Path

import numpy as np
import pandas as pd

from nbaprops import availability as av
from nbaprops import structural as st
from scripts.run_baseline import OUT, PARAMS, SEASONS, load

ROOT = Path(__file__).resolve().parents[1]
TESTS = ["2023-24", "2024-25", "2025-26"]
STATUSES = ["Available", "Probable", "Questionable", "Doubtful", "Out"]
PLACEHOLDER = {"Out": 0.0, "Doubtful": 0.08, "Questionable": 0.55, "Probable": 0.93, "Available": 1.0}
DAYS = [(0, 0, "0"), (1, 2, "1-2"), (3, 6, "3-6"), (7, 10_000, "7+")]
RIDGE = 1.0


def reason_type(r: str | None) -> str:
    r = r if isinstance(r, str) else ""
    if "Injury Management" in r or r.strip().startswith("Rest"):
        return "rest"
    if r.startswith(("Injury/Illness", "Concussion", "Return to Competition", "Health and Safety")):
        return "injury"
    return "other"


def days_bucket(d: int) -> str:
    return next(lab for lo, hi, lab in DAYS if lo <= d <= hi)


# ------------------------------------------------------------------ data
def build() -> pd.DataFrame:
    params = json.loads(PARAMS.read_text())
    games, pg = load("games"), load("player_games")
    rep = pd.concat([pd.read_parquet(OUT / s / "injury_asof.parquet").assign(season=s) for s in SEASONS], ignore_index=True)
    rep = rep[rep["player"].notna()]
    unmatched = int(rep["nba_player_id"].isna().sum())
    rep = rep.dropna(subset=["nba_player_id"]).drop_duplicates(["game_id", "nba_player_id"])
    rep["nba_player_id"] = rep["nba_player_id"].astype("Int64")

    listed_box = pg[["game_id", "nba_player_id"]].dropna().astype({"nba_player_id": "Int64"})
    extra = rep.merge(listed_box.assign(_b=True), on=["game_id", "nba_player_id"], how="left")
    extra = extra[extra["_b"].isna()]
    extra = pd.DataFrame({"game_id": extra["game_id"], "espn_player_id": None, "nba_player_id": extra["nba_player_id"],
                          "player_name": extra["player"], "team": extra["team"], "did_not_play": True,
                          "dq_flag": False, "is_target": True})
    df = st.prepare(pd.concat([pg.assign(is_target=False), extra], ignore_index=True), games,
                    pd.read_parquet(OUT / "players.parquet"))
    proj = st.project(df, params["padding_minutes"], params["rookie_minutes"])
    share = av.appearance_share(df, games, params["appearance_prior"])
    d = proj[["game_id", "player_key", "team", "season", "game_date", "tip_utc", "proj_min", "proj_pts", "proj_pra"]].join(share)
    act = st.add_combos(df[["min"] + list(st.COUNTS) + ["fg2m", "fg3m", "ftm", "pts"]].copy())
    d["appeared"] = df["played"].values
    d["act_pts"] = np.where(d["appeared"], act["pts"], 0.0)
    d["act_pra"] = np.where(d["appeared"], act["pra"], 0.0)
    d["nba_player_id"] = pd.to_numeric(df["nba_player_id"], errors="coerce").astype("Int64").values
    d["team_game_no"] = df["team_game_no"].values

    # prior-10-game mpg (games played before this row, any season)
    mins, played, mpg = df["min"].to_numpy(float), df["played"].to_numpy(), np.full(len(df), np.nan)
    for _, idx in df.groupby("player_key", sort=False).indices.items():
        hist: list[float] = []
        for i in idx:
            if hist:
                mpg[i] = float(np.mean(hist[-10:]))
            if played[i]:
                hist.append(mins[i])
    d["mpg10"] = mpg

    dq = df.groupby(["game_id", "team"])["dq_flag"].transform(lambda x: x.fillna(False).astype(bool).any())
    d = d[~dq.values].copy()
    d = d.merge(rep[["game_id", "nba_player_id", "status", "reason"]], on=["game_id", "nba_player_id"], how="left")

    # days since this status was first listed: same status on consecutive team games (same season)
    lst = d[d["status"].notna()].sort_values("tip_utc")
    first = {}
    days = pd.Series(0, index=lst.index)
    for (pk, season), g in lst.groupby(["player_key", "season"], sort=False):
        prev_no, prev_status, start = None, None, None
        for i, r in zip(g.index, g.itertuples(index=False)):
            if prev_no is None or r.team_game_no != prev_no + 1 or r.status != prev_status:
                start = r.game_date
            days[i] = (r.game_date - start).days
            prev_no, prev_status = r.team_game_no, r.status
    d.loc[lst.index, "days_listed"] = days
    d["rtype"] = d["reason"].map(reason_type).where(d["status"].notna())
    d["dbucket"] = d["days_listed"].map(lambda x: days_bucket(int(x)) if pd.notna(x) else None)
    d["mpg20"] = (d["mpg10"] >= 20).astype(int)
    d.attrs["unmatched_report_rows"] = unmatched
    return d


# ------------------------------------------------------------------ logistic model
def design(d: pd.DataFrame) -> tuple[np.ndarray, list[str]]:
    """Per-status intercept + per-status effects (mpg>=20, reason rest/other vs injury, days buckets vs 0)."""
    cols, names = [], []
    for s in STATUSES:
        is_s = (d["status"] == s).to_numpy(float)
        feats = {"": np.ones(len(d)), "mpg20": d["mpg20"].to_numpy(float),
                 "rest": (d["rtype"] == "rest").to_numpy(float), "other": (d["rtype"] == "other").to_numpy(float)}
        feats.update({f"days {lab}": (d["dbucket"] == lab).to_numpy(float) for _, _, lab in DAYS[1:]})
        for k, v in feats.items():
            cols.append(is_s * v)
            names.append(f"{s}{' x ' + k if k else ''}")
    return np.column_stack(cols), names


def fit(X: np.ndarray, y: np.ndarray, names: list[str], iters: int = 50) -> np.ndarray:
    pen = np.array([0.01 if " x " not in n else RIDGE for n in names])  # tiny on intercepts: Out ~ never plays
    b = np.zeros(X.shape[1])
    for _ in range(iters):
        p = 1 / (1 + np.exp(-X @ b))
        g = X.T @ (p - y) + pen * b
        H = (X * (p * (1 - p))[:, None]).T @ X + np.diag(pen + 1e-6)
        step = np.linalg.solve(H, g)
        b -= step
        if np.abs(step).max() < 1e-8:
            break
    return b


def predict(X: np.ndarray, b: np.ndarray) -> np.ndarray:
    return 1 / (1 + np.exp(-X @ b))


# ------------------------------------------------------------------ evaluation
def scores(x: pd.DataFrame, p: pd.Series) -> dict:
    return {"n": len(x), "rate": float(x["appeared"].mean()), "brier": float(((p - x["appeared"]) ** 2).mean()),
            "ev_pts": float((p * x["proj_pts"] - x["act_pts"]).abs().mean()),
            "ev_pra": float((p * x["proj_pra"] - x["act_pra"]).abs().mean())}


def main() -> None:
    d = build()
    d = d[d["proj_pts"].notna()].copy()
    listed = d["status"].notna()
    d["p_place"] = d["status"].map(PLACEHOLDER).where(listed, d["app_share"])
    d["p_model"] = d["p_place"]
    coefs = {}
    for s in ["2022-23"] + TESTS:
        tr = d[listed & (d["season"] < s)]
        Xtr, names = design(tr)
        b = fit(Xtr, tr["appeared"].to_numpy(float), names)
        coefs[s] = dict(zip(names, b))
        te = listed & (d["season"] == s)
        Xte, _ = design(d[te])
        d.loc[te, "p_model"] = predict(Xte, b)

    d.loc[d["season"] >= "2022-23", ["game_id", "player_key", "season", "p_place", "p_model"]].to_parquet(
        OUT / "pplay_walkforward.parquet", index=False)                    # used by scripts/minutes_model.py
    md = ["# Milestone 5: injury status -> P(play), logistic, walk-forward", "",
          "Population: box-listed players + players on the as-of report (last report <= tip - 60 min), DQ team-games "
          f"excluded; {d.attrs.get('unmatched_report_rows', 0)} report rows without an NBA id left out. Outcome: appeared "
          "(min > 0). Model for season S fit on all earlier seasons (2022-23 fit on 2021-22 = tuning reference). "
          "EV error = MAE of P(play) x structural projection vs actual (0 if he did not appear). Lower is better.", ""]
    for s in TESTS:
        x = d[d["season"] == s]
        L, U = x[x["status"].notna()], x[x["status"].isna()]
        rows = [("Listed: placeholder (0.93/0.55/0.08/0, Available 1)", L, L["p_place"]),
                ("Listed: last-10-active-games share (ignores status)", L, L["app_share"]),
                ("Listed: logistic (this milestone)", L, L["p_model"]),
                ("Not listed: last-10-active-games share (both systems)", U, U["app_share"]),
                ("All: current (placeholder + share)", x, x["p_place"]),
                ("All: new (logistic + share)", x, x["p_model"])]
        md += [f"## {s} (test)", "", "| P(play) | n | appeared | Brier | EV PTS | EV PRA |", "|---|---|---|---|---|---|"]
        for name, xx, p in rows:
            r = scores(xx, p)
            md.append(f"| {name} | {r['n']:,} | {r['rate']:.3f} | {r['brier']:.4f} | {r['ev_pts']:.3f} | {r['ev_pra']:.3f} |")
        md += ["", "| status | n | appeared | placeholder | logistic mean | Brier placeholder → logistic |", "|---|---|---|---|---|---|"]
        for st_ in STATUSES:
            z = L[L["status"] == st_]
            if len(z):
                md.append(f"| {st_} | {len(z):,} | {z['appeared'].mean():.3f} | {PLACEHOLDER[st_]:.2f} | {z['p_model'].mean():.3f} | "
                          f"{((z['p_place'] - z['appeared']) ** 2).mean():.4f} → {((z['p_model'] - z['appeared']) ** 2).mean():.4f} |")
        md.append("")

    # final model on 2021-26 and its table
    tr = d[listed]
    X, names = design(tr)
    b = fit(X, tr["appeared"].to_numpy(float), names)
    cells = []
    for s_ in STATUSES:
        for m in (0, 1):
            for rt in ("injury", "rest", "other"):
                for _, _, lab in DAYS:
                    cell = pd.DataFrame({"status": [s_], "mpg20": [m], "rtype": [rt], "dbucket": [lab]})
                    p = float(predict(design(cell)[0], b)[0])
                    obs = tr[(tr["status"] == s_) & (tr["mpg20"] == m) & (tr["rtype"] == rt) & (tr["dbucket"] == lab)]
                    cells.append({"status": s_, "mpg>=20": bool(m), "reason": rt, "days listed": lab, "p_play": p,
                                  "n": len(obs), "observed": float(obs["appeared"].mean()) if len(obs) else None})
    cells = pd.DataFrame(cells)
    md += ["## Fitted table (model fit on 2021-26, for use from 2026-27)", "",
           "Main cells (n >= 30 observations); the full table is in reference/pplay_model.json.", "",
           "| status | mpg ≥ 20 | reason | days listed | P(play) | observed | n |", "|---|---|---|---|---|---|---|"]
    for r in cells[cells["n"] >= 30].itertuples(index=False):
        md.append(f"| {r.status} | {'yes' if r[1] else 'no'} | {r.reason} | {r[3]} | {r.p_play:.3f} | {r.observed:.3f} | {r.n:,} |")
    (ROOT / "reference" / "pplay_model.json").write_text(json.dumps({
        "features": names, "coef": b.tolist(), "fit_seasons": SEASONS, "ridge": RIDGE,
        "days_buckets": [lab for _, _, lab in DAYS], "walk_forward_coefs": coefs,
        "table": cells.to_dict("records")}, indent=1))
    (ROOT / "reports" / "m5_pplay.md").write_text("\n".join(md) + "\n", encoding="utf-8")
    print("\n".join(md))


if __name__ == "__main__":
    main()
