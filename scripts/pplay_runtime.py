"""Milestone 5 parity check: P(play) scored with the report a live run would actually have seen.

    python -m scripts.pplay_runtime

Live runs (scripts/daily.py) read the last official report at ~10:00 ET (morning) and ~17:30 ET (pre-tip; only
games that have not tipped by then), not the one at tip - 60. For each run time: latest report stamped <= that
time, rows for the game's date and teams, names matched as in scripts/injury_backfill.py. Players not on that
report fall back to the last-10-active-games share (teams the report does not cover yet: live uses ESPN roster
flags, which have no history, so here they count as not listed). Features as in scripts/pplay_model.py, with
days-listed rebuilt from earlier games' statuses + the run's status, plus hours before tip.

Models (each test season fit on earlier seasons only):
  placeholder   0.93 / 0.55 / 0.08 / 0, Available 1
  tip-60        the Milestone 5 model as fit (no run-time information)
  hours-aware   one model on tip-60 + morning + pre-tip rows with per-status hours-before-tip buckets
  separate      one model per run time, fit on that run time's rows
The model used at each run time is chosen on 2022-23 (fit on 2021-22) by Brier; 2023-26 are reported.
Writes reports/m5_pplay_runtime.md and reference/pplay_runtime.json.
"""
from __future__ import annotations

import datetime as dt
import json
from pathlib import Path

import numpy as np
import pandas as pd

from nbaprops.crosswalk import norm_name
from nbaprops.pplay import HOURS, design_h, hours_bucket  # shared with live runs
from scripts import injury_backfill as ib
from scripts import pplay_model as pm
from scripts.run_baseline import OUT, SEASONS

ROOT = Path(__file__).resolve().parents[1]
RUNS = {"morning": dt.time(10, 0), "pretip": dt.time(17, 30)}
VALID = "2022-23"


def runtime_status(d: pd.DataFrame) -> dict[str, pd.DataFrame]:
    """run -> rows (game_id, nba_player_id, status, reason, report_ts) from the last report <= run time."""
    league = ib.all_names()
    out = {r: [] for r in RUNS}
    for s in SEASONS:
        g = ib.season_games(s)
        rep = pd.read_parquet(OUT / s / "injury_reports.parquet")
        rep = rep[rep["player"].notna()]
        rep["report_ts"] = pd.to_datetime(rep["report_ts"])
        pg = pd.read_parquet(OUT / s / "player_games.parquet")[["team", "nba_player_id", "player_name"]].dropna()
        pg["key"] = pg["player_name"].map(norm_name)
        tr = pg.drop_duplicates(["team", "nba_player_id"])
        by_team = {(t, k): int(n) for t, k, n in zip(tr["team"], tr["key"], tr["nba_player_id"])}
        u = tr.drop_duplicates("nba_player_id").groupby("key")["nba_player_id"].agg(list)
        season_wide = {k: int(v[0]) for k, v in u.items() if len(v) == 1}
        reports = rep[["pdf", "report_ts"]].drop_duplicates().sort_values("report_ts")
        ts = reports["report_ts"].to_numpy()
        for run, t in RUNS.items():
            for x in g.itertuples(index=False):
                at = dt.datetime.combine(x.tip_et.date(), t)
                if run == "pretip" and x.tip_et.tz_localize(None) <= at:
                    continue                                    # live pre-tip skips games already tipped
                i = np.searchsorted(ts, np.datetime64(at), side="right") - 1
                if i < 0:
                    continue
                pdf = reports.iloc[i]["pdf"]
                r = rep[(rep["pdf"] == pdf) & (rep["game_date"] == x.tip_et.date().isoformat())
                        & rep["team"].isin([x.home, x.away])]
                for y in r.itertuples(index=False):
                    key = ib._flip(y.player)
                    nba = by_team.get((y.team, key)) or season_wide.get(key) or league.get(key)
                    if nba:
                        out[run].append({"game_id": x.game_id, "nba_player_id": nba, "status": y.status,
                                         "reason": y.reason, "report_ts": y.report_ts,
                                         "hours": (x.tip_et.tz_localize(None) - y.report_ts).total_seconds() / 3600})
    return {r: pd.DataFrame(v).drop_duplicates(["game_id", "nba_player_id"]) for r, v in out.items()}


def with_run(d: pd.DataFrame, rs: pd.DataFrame, run: str) -> pd.DataFrame:
    """Population rows with the run's status/reason/hours and days-listed rebuilt for that run."""
    x = d.drop(columns=["status", "reason", "rtype", "dbucket"]).merge(
        rs.assign(nba_player_id=rs["nba_player_id"].astype("Int64")), on=["game_id", "nba_player_id"], how="left")
    if run == "pretip":
        x = x[x["pretip_game"]]                          # live pre-tip only projects games tipping after 17:30
    # days listed: same status on consecutive team games, earlier games at their tip-60 status
    prev = d[["player_key", "season", "team", "team_game_no", "status", "days_listed", "game_date"]].rename(
        columns={"status": "p_status", "days_listed": "p_days", "game_date": "p_date"})
    prev["team_game_no"] = prev["team_game_no"] + 1
    prev = prev.drop_duplicates(["player_key", "season", "team", "team_game_no"])
    x = x.merge(prev, on=["player_key", "season", "team", "team_game_no"], how="left")
    cont = x["status"].notna() & (x["p_status"] == x["status"])
    x["days_listed"] = np.where(cont, x["p_days"].fillna(0) + (x["game_date"] - x["p_date"]).dt.days, 0)
    x["rtype"] = x["reason"].map(pm.reason_type).where(x["status"].notna())
    x["dbucket"] = x["days_listed"].map(lambda v: pm.days_bucket(int(v)))
    x["hbucket"] = x["hours"].map(lambda h: hours_bucket(h) if pd.notna(h) else None)
    x["run"] = run
    return x


def brier(p, y) -> float:
    return float(np.mean((np.asarray(p) - np.asarray(y)) ** 2))


def main() -> None:
    d = pm.build()
    d = d[d["proj_pts"].notna()].copy()
    et = lambda t: pd.to_datetime(t).dt.tz_convert(ib.ET).dt.tz_localize(None)
    d["pretip_game"] = et(d["tip_utc"]).dt.time > RUNS["pretip"]
    tip60 = d.copy()
    rep60 = pd.concat([pd.read_parquet(OUT / s / "injury_asof.parquet") for s in SEASONS])[["game_id", "nba_player_id", "report_ts"]]
    rep60 = rep60.dropna(subset=["nba_player_id"]).drop_duplicates(["game_id", "nba_player_id"])
    tip60 = tip60.merge(rep60.assign(nba_player_id=rep60["nba_player_id"].astype("Int64")), on=["game_id", "nba_player_id"], how="left")
    tip60["hours"] = (et(tip60["tip_utc"]) - pd.to_datetime(tip60["report_ts"])).dt.total_seconds() / 3600
    tip60["hbucket"] = tip60["hours"].map(lambda h: hours_bucket(h) if pd.notna(h) else None)
    tip60["run"] = "tip-60"
    rs = runtime_status(d)
    runs = {"tip-60": tip60, **{r: with_run(d, rs[r], r) for r in RUNS}}

    preds = {}                                    # (run, season) -> frame with p_* columns
    for s in [VALID, "2023-24", "2024-25", "2025-26"]:
        tr = {k: v[(v["season"] < s) & v["status"].notna()] for k, v in runs.items()}
        X60, n60 = pm.design(tr["tip-60"])
        b60 = pm.fit(X60, tr["tip-60"]["appeared"].to_numpy(float), n60)
        stack = pd.concat(tr.values(), ignore_index=True)
        Xh, nh = design_h(stack)
        bh = pm.fit(Xh, stack["appeared"].to_numpy(float), nh)
        sep = {}
        for r in RUNS:
            Xr, nr = pm.design(tr[r])
            sep[r] = pm.fit(Xr, tr[r]["appeared"].to_numpy(float), nr)
        for r in ["tip-60", *RUNS]:
            x = runs[r][runs[r]["season"] == s].copy()
            L = x["status"].notna()
            x["p_place"] = x["status"].map(pm.PLACEHOLDER).where(L, x["app_share"])
            for col, fn in (("p_tip60", lambda z: pm.predict(pm.design(z)[0], b60)),
                            ("p_hours", lambda z: pm.predict(design_h(z)[0], bh)),
                            ("p_sep", lambda z: pm.predict(pm.design(z)[0], sep[r]) if r in sep else pm.predict(pm.design(z)[0], b60))):
                x[col] = x["p_place"]
                if L.any():
                    x.loc[L, col] = fn(x[L])
            preds[(r, s)] = x

    models = {"p_place": "placeholder", "p_tip60": "tip-60 model", "p_hours": "hours-aware", "p_sep": "separate per run"}
    choice = {}
    for r in RUNS:
        v = preds[(r, VALID)]
        L = v[v["status"].notna()]
        choice[r] = min(["p_tip60", "p_hours", "p_sep"], key=lambda c: brier(L[c], L["appeared"]))

    md = ["# Milestone 5 parity: P(play) with the report a live run would have seen", "",
          "Morning = last report <= 10:00 ET on game day; pre-tip = last report <= 17:30 ET (games tipping after 17:30); "
          "tip-60 = what the model was fit on. Players not on that report use the last-10-active-games share. "
          "Brier, lower is better; each test season's models fit on earlier seasons only.", "",
          "## Coverage", "", "| run | season | games with a report row | report median hours before tip | listed players | "
          "of them still on the tip-60 report |", "|---|---|---|---|---|---|"]
    for r in ["tip-60", *RUNS]:
        for s in ["2023-24", "2024-25", "2025-26"]:
            x = preds[(r, s)]
            L = x[x["status"].notna()]
            same = L.merge(tip60[["game_id", "player_key", "status"]].rename(columns={"status": "s60"}),
                           on=["game_id", "player_key"], how="left")
            md.append(f"| {r} | {s} | {L['game_id'].nunique():,} / {x['game_id'].nunique():,} | {L['hours'].median():.1f} | "
                      f"{len(L):,} | {(same['s60'] == same['status']).mean():.1%} same status |")
    md += ["", "## Validation 2022-23: model per run time (listed players, Brier)", "",
           "| run | placeholder | tip-60 model | hours-aware | separate per run | chosen |", "|---|---|---|---|---|---|"]
    for r in RUNS:
        L = preds[(r, VALID)][preds[(r, VALID)]["status"].notna()]
        md.append(f"| {r} | " + " | ".join(f"{brier(L[c], L['appeared']):.4f}" for c in models) + f" | {models[choice[r]]} |")
    for s in ["2023-24", "2024-25", "2025-26"]:
        md += ["", f"## {s} (test): Brier by status and run time", "",
               "| run | status | n | appeared | placeholder | tip-60 model | hours-aware | separate | chosen (mean P) |",
               "|---|---|---|---|---|---|---|---|---|"]
        for r in ["tip-60", *RUNS]:
            x = preds[(r, s)]
            ch = choice.get(r, "p_tip60")
            for st_ in pm.STATUSES + ["not listed", "all players"]:
                z = x if st_ == "all players" else (x[x["status"].isna()] if st_ == "not listed" else x[x["status"] == st_])
                if not len(z):
                    continue
                md.append(f"| {r} | {st_} | {len(z):,} | {z['appeared'].mean():.3f} | "
                          + " | ".join(f"{brier(z[c], z['appeared']):.4f}" for c in models)
                          + f" | {brier(z[ch], z['appeared']):.4f} ({z[ch].mean():.3f}) |")
    md += ["", "## Questionable calibration (test seasons pooled): mean P vs observed", "",
           "| run | n | observed | placeholder | tip-60 model | hours-aware | separate |", "|---|---|---|---|---|---|---|"]
    for r in ["tip-60", *RUNS]:
        z = pd.concat([preds[(r, s)] for s in ["2023-24", "2024-25", "2025-26"]])
        z = z[z["status"] == "Questionable"]
        md.append(f"| {r} | {len(z):,} | {z['appeared'].mean():.3f} | " + " | ".join(f"{z[c].mean():.3f}" for c in models) + " |")
    md += ["", "Chosen per run time (on 2022-23): " + ", ".join(f"{r}: **{models[c]}**" for r, c in choice.items()) + "."]
    (ROOT / "reports" / "m5_pplay_runtime.md").write_text("\n".join(md) + "\n", encoding="utf-8")
    # live model (nbaprops/pplay.py): the hours-aware model refit on every season (as pplay_model.json's coef)
    stack = pd.concat([v[v["status"].notna()] for v in runs.values()], ignore_index=True)
    Xh, nh = design_h(stack)
    bh = pm.fit(Xh, stack["appeared"].to_numpy(float), nh)
    (ROOT / "reference" / "pplay_runtime.json").write_text(json.dumps({"choice": {r: models[c] for r, c in choice.items()},
                                                                       "hours_buckets": [lab for _, _, lab in HOURS],
                                                                       "features": nh, "coef": [float(v) for v in bh],
                                                                       "fit_seasons": SEASONS, "fit_rows": len(stack)}, indent=1))
    print("\n".join(md))


if __name__ == "__main__":
    main()
