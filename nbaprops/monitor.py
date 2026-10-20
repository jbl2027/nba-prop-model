"""Milestone 9 learning loop, nightly part (spec Section 8): runs after overnight grading when NBAPROPS_MONITOR=on.

1. Distribution grading (dist_grades, sql/008): latest pre-tip distribution per player-game -> randomized PIT (as
   served, and raw via the inverse recalibration map), CRPS on the integer grid.
2. Error analysis by segment (monitor_daily, sql/009): additive daily sums per model version x mode x segment x stat
   (bias, MAE, RMSE inputs; 50% / 80% coverage, CRPS, PIT histogram; P(stat >= line) reliability bins; P(play)
   calibration by status), so any rolling window is a sum. Segments: all, projected-minutes bucket, position, home /
   away, confidence, on the injury report, team changer, |spread| bucket.
3. Watch list (the M8 / M5 items): 50% / 80% coverage by stat, PTS >= 20 reliability, mean bias of the distributions
   (PTS / PRA), Probable / Questionable P(play) calibration by run time, minutes interval coverage.
4. Drift monitors (model_alerts, sql/009): rolling 14 days per stat. Spec 8.5 alert + forced retrain: |bias| > 0.5 SD
   of the residual, or 80% coverage outside 75-85%. Watch-level warnings: coverage outside target +- 2 pp, bias
   significant (|t| > 3) and > 0.1 SD, reliability bin off by > 5 pp, P(play) off by > 4 pp, MAE > 110% of the
   backtest reference, champion artifact older than 35 days (monthly retrain), feature audit older than 92 days.
   An alert stays open until its condition clears (status resolved, with the date).
5. Live recalibration window (sim_recal): trailing 60 game dates of raw PITs and M6 minutes residuals, once there
   are >= 20 graded game dates and >= 2,000 rows; until then the backtest's last window stays in force.
6. Champion / challenger (challenger_status): the M7 shadow scored nightly with scripts/shadow_report's rule; no
   promotion is ever automatic, and none is eligible inside the season-start freeze (reference/learning_loop.json).
"""
from __future__ import annotations

import datetime as dt
import json
import logging
import os
import zlib
from pathlib import Path

import numpy as np
import pandas as pd

from nbaprops import simulate as sim

log = logging.getLogger(__name__)
REF = Path(__file__).resolve().parents[1] / "reference"
CONFIG = REF / "learning_loop.json"
STATS = sim.STATS                                        # min pts reb ast fg3m stl blk tov pra pr pa ra
PROB_LINES = {"pts": [20], "reb": [8], "ast": [6], "fg3m": [2], "pra": [30]}
SHADOW_KIND = {"live": "shadow", "replay": "replay_shadow"}
MIN_BUCKETS = [(0, 15, "<15"), (15, 24, "15-24"), (24, 32, "24-32"), (32, 99, "32+")]


def config() -> dict:
    return json.loads(CONFIG.read_text())


def frozen(day: dt.date, cfg: dict | None = None) -> bool:
    """Season-start promotion freeze (spec 8.5): the first freeze_days days after opening night."""
    cfg = cfg or config()
    start = dt.date.fromisoformat(cfg["season_start"])
    return start <= day < start + dt.timedelta(days=cfg["freeze_days"])


# ------------------------------------------------------------------ 1. distribution grading
def _uniform(keys) -> np.ndarray:
    """Deterministic U(0, 1) per key (randomized PIT reproducible across reruns)."""
    return np.array([(zlib.crc32(k.encode()) % 1_000_003) / 1_000_003 for k in keys])


def survival(lo: int, n: int, sf: np.ndarray, k: np.ndarray) -> np.ndarray:
    """P(X >= k) from a stored window (k < lo -> 1, k >= lo + n -> 0)."""
    k = np.asarray(k)
    inside = (k >= lo) & (k < lo + n)
    v = np.where(k < lo, 1.0, 0.0)
    v[inside] = sf[k[inside] - lo] / 10000.0
    return v


def pit_crps(lo: int, n: int, sf: np.ndarray, y: float, u: float) -> tuple[float, float]:
    """Randomized PIT and CRPS (sum over integers of (F(k) - 1{y <= k})^2) for integer outcome y."""
    y = int(round(y))
    F = lambda k: 1.0 - survival(lo, n, sf, np.asarray(k) + 1)
    lo_k, hi_k = min(lo - 1, y) - 1, max(lo + n, y) + 1
    k = np.arange(max(lo_k, 0), hi_k + 1)
    crps = float(np.sum((F(k) - (y <= k)) ** 2))
    Fy, Fy1 = float(F(np.array([y]))[0]), float(F(np.array([y - 1]))[0]) if y > 0 else 0.0
    return Fy1 + u * (Fy - Fy1), crps


def recal_maps(sources: set[str], store) -> dict[str, dict]:
    """recal source -> {knots, maps} (backtest window from sim_params.json, live windows from sim_recal)."""
    cfg = json.loads((REF / "sim_params.json").read_text())
    r = cfg.get("recal_last", {})
    out = {s: {"knots": r.get("knots"), "maps": r.get("maps", {})} for s in sources if s.startswith("backtest")}
    live = [s.removeprefix("live-") for s in sources if s.startswith("live-")]
    if live:
        rows = store.read("sim_recal", "asof_date,payload", {"asof_date": f"in.({','.join(live)})"})
        for row in rows.itertuples(index=False):
            pl = json.loads(row.payload) if isinstance(row.payload, str) else row.payload
            out[f"live-{row.asof_date}"] = {"knots": pl["knots"], "maps": pl["maps"]}
    return out


def _arr(v) -> np.ndarray:
    return np.asarray(json.loads(v) if isinstance(v, str) else v, dtype=float)


def grade_dists(dists: pd.DataFrame, proj: pd.DataFrame, grades: pd.DataFrame, store, now_utc, kind: str = "live") -> pd.DataFrame:
    """dist_grades rows: latest pre-tip live champion distribution per player-game, players who played."""
    if not len(dists):
        return pd.DataFrame()
    p = proj[(proj["run_kind"] == kind)][["run_id", "game_id", "player_key", "mode", "asof_utc", "model_version", "game_date"]]
    g = grades[grades["played"].astype(bool) & ~grades["dq_excluded"].astype(bool)]
    d = dists.merge(p, on=["run_id", "game_id", "player_key"]).merge(
        g[["run_id", "game_id", "player_key"] + [f"act_{s}" for s in STATS]], on=["run_id", "game_id", "player_key"])
    d = d.sort_values("asof_utc").drop_duplicates(["game_id", "player_key", "mode"], keep="last")
    maps = recal_maps(set(d["recal"]), store)
    rows = []
    for r in d.itertuples(index=False):
        lo, n, off, sf = _arr(r.sf_lo).astype(int), _arr(r.sf_n).astype(int), _arr(r.sf_off).astype(int), _arr(r.sf)
        u = _uniform([f"{r.game_id}|{r.player_key}|{s}" for s in STATS])
        mp = maps.get(r.recal, {})
        pit, raw, crps = [], [], []
        for i, s in enumerate(STATS):
            pv, c = pit_crps(lo[i], n[i], sf[off[i]:off[i] + n[i]], getattr(r, f"act_{s}"), u[i])
            m = mp.get("maps", {}).get(s)
            pit.append(pv); crps.append(c)
            raw.append(float(np.interp(pv, m, mp["knots"])) if m is not None and mp.get("knots") else pv)
        rows.append({"run_id": r.run_id, "game_id": r.game_id, "player_key": r.player_key, "game_date": str(r.game_date)[:10],
                     "mode": r.mode, "model_version": r.model_version,
                     "pit": [int(round(v * 10000)) for v in pit], "pit_raw": [int(round(v * 10000)) for v in raw],
                     "crps_x100": [int(round(v * 100)) for v in crps], "graded_utc": now_utc.isoformat(timespec="seconds")})
    return pd.DataFrame(rows)


# ------------------------------------------------------------------ 2. daily aggregates
def segments(x: pd.DataFrame) -> dict[str, pd.Series]:
    pm = pd.to_numeric(x["proj_min"], errors="coerce")
    sp = pd.to_numeric(x["spread_home"], errors="coerce").abs()
    return {"all": pd.Series("all", index=x.index),
            "min_bucket": pd.cut(pm, [b[0] for b in MIN_BUCKETS] + [99], right=False,
                                 labels=[b[2] for b in MIN_BUCKETS]).astype(str),
            "position": x["pos_group"].fillna("?").astype(str),
            "venue": np.where(x["is_home"].astype(bool), "home", "away"),
            "confidence": x["confidence"].fillna("?").astype(str),
            "injury_report": np.where(x["injury_status"].notna(), "listed", "not listed"),
            "team_changer": np.where(x["team_changer"].fillna(False).astype(bool), "first 15 games", "no"),
            "spread": pd.cut(sp, [0, 5, 10, 99], right=False, labels=["<5", "5-10", "10+"]).astype(str).where(sp.notna(), "no line")}


def _row(day, ver, mode, metric, seg, lev, stat, **v) -> dict:
    return {"game_date": day, "model_version": ver, "mode": mode, "metric": metric, "segment": seg, "level": str(lev),
            "stat": stat, **v}


def daily_rows(proj: pd.DataFrame, grades: pd.DataFrame, dgrades: pd.DataFrame, dists: pd.DataFrame,
               now_utc, kind: str = "live") -> pd.DataFrame:
    """monitor_daily rows for the graded games (latest version per player-game x mode, as v_results)."""
    if not len(grades):
        return pd.DataFrame()
    cols = ["run_id", "game_id", "player_key", "model_version", "asof_utc", "proj_min", "pos_group", "is_home",
            "confidence", "injury_status", "injury_source", "team_changer", "spread_home"]
    x = grades.merge(proj[[c for c in cols if c in proj]], on=["run_id", "game_id", "player_key"],
                     suffixes=("", "_p"))
    x = x[x["run_kind"].isin((kind, SHADOW_KIND[kind]))]
    x = x.sort_values("asof_utc").drop_duplicates(["game_id", "player_key", "mode", "model_version"], keep="last")
    out = []
    ok = x["played"].astype(bool) & ~x["dq_excluded"].astype(bool)
    for (day, ver, mode), grp in x[ok].groupby(["game_date", "model_version", "mode"]):
        segs = segments(grp)
        if "+m7-rates-" in ver or mode != "pretip":              # segments for the champion's pre-tip run only
            segs = {"all": segs["all"]}
        for seg, lab in segs.items():
            for lev, gg in grp.groupby(np.asarray(lab)):
                for s in STATS:
                    e = pd.to_numeric(gg[f"err_{s}"], errors="coerce").dropna()
                    if len(e):
                        out.append(_row(day, ver, mode, "point", seg, lev, s, n=len(e), sum_err=float(e.sum()),
                                        sum_abs=float(e.abs().sum()), sum_sq=float((e ** 2).sum())))
    # P(play) calibration by status (every graded row, played or not; DQ games excluded)
    y = x[~x["dq_excluded"].astype(bool) & ~x["model_version"].str.contains(r"\+m7-rates-", regex=True)]
    status = y["injury_status"].fillna("not listed").where(y.get("injury_source", pd.Series("", index=y.index)) != "espn_roster",
                                                           "espn flag")
    for (day, ver, mode, stt), gg in y.assign(_s=status).groupby(["game_date", "model_version", "mode", "_s"]):
        pp, pl = gg["p_play"].astype(float), gg["played"].astype(float)
        out.append(_row(day, ver, mode, "pplay", "status", stt, "-", n=len(gg), sum_p=float(pp.sum()), sum_y=float(pl.sum()),
                        sum_brier=float(((pp - pl) ** 2).sum())))
    # distributions: coverage / CRPS / PIT histogram / mean bias, by minutes bucket; P(stat >= line) reliability
    if len(dgrades):
        dg = dgrades.merge(x[["run_id", "game_id", "player_key", "proj_min"] + [f"act_{s}" for s in STATS]],
                           on=["run_id", "game_id", "player_key"])
        dg = dg.merge(dists[["run_id", "game_id", "player_key", "mean_x10", "sf_lo", "sf_n", "sf_off", "sf"]],
                      on=["run_id", "game_id", "player_key"])
        pits, crps = np.stack(dg["pit"].map(_arr)) / 10000, np.stack(dg["crps_x100"].map(_arr)) / 100
        means = np.stack(dg["mean_x10"].map(_arr)) / 10
        lab = segments(dg.assign(pos_group=None, is_home=False, confidence=None, injury_status=None, team_changer=False,
                                 spread_home=np.nan))["min_bucket"]
        for (day, ver, mode), idx in dg.groupby(["game_date", "model_version", "mode"]).groups.items():
            ii = dg.index.get_indexer(idx)
            for lev in ["all"] + ([b[2] for b in MIN_BUCKETS] if mode == "pretip" else []):
                jj = ii if lev == "all" else ii[np.asarray(lab)[ii] == lev]
                if not len(jj):
                    continue
                for k, s in enumerate(STATS):
                    u = pits[jj, k]
                    err = means[jj, k] - dg[f"act_{s}"].to_numpy(float)[jj]
                    out.append(_row(day, ver, mode, "dist", "all" if lev == "all" else "min_bucket", lev, s, n=len(jj),
                                    hit50=int(((u >= 0.25) & (u <= 0.75)).sum()), hit80=int(((u >= 0.1) & (u <= 0.9)).sum()),
                                    sum_crps=float(crps[jj, k].sum()), sum_err=float(err.sum()),
                                    pit_hist=np.bincount(np.minimum((u * 10).astype(int), 9), minlength=10).tolist()))
            for s, lines in PROB_LINES.items():
                k = STATS.index(s)
                for line in lines:
                    pv = np.array([survival(int(_arr(r.sf_lo)[k]), int(_arr(r.sf_n)[k]),
                                            _arr(r.sf)[int(_arr(r.sf_off)[k]):int(_arr(r.sf_off)[k]) + int(_arr(r.sf_n)[k])],
                                            np.array([line]))[0] for r in dg.iloc[ii].itertuples(index=False)])
                    ov = (dg[f"act_{s}"].to_numpy(float)[ii] >= line).astype(float)
                    b = np.minimum((pv * 10).astype(int), 9)
                    for j in np.unique(b):
                        m = b == j
                        out.append(_row(day, ver, mode, "prob", f"{s}>={line}", j, s, n=int(m.sum()), sum_p=float(pv[m].sum()),
                                        sum_y=float(ov[m].sum()), sum_brier=float(((pv[m] - ov[m]) ** 2).sum())))
    df = pd.DataFrame(out)
    if len(df):
        df["game_date"] = df["game_date"].astype(str).str[:10]
        df["computed_utc"] = now_utc.isoformat(timespec="seconds")
    return df


# ------------------------------------------------------------------ 3-4. drift monitors / alerts
def _window(md: pd.DataFrame, **f) -> pd.DataFrame:
    for k, v in f.items():
        md = md[md[k] == v]
    return md


def drift_alerts(md: pd.DataFrame, day: dt.date, champion_prefix: str, cfg: dict, extra: list[dict]) -> list[dict]:
    """Conditions over the trailing window (monitor_daily rows already limited to it) for the champion version
    family (model_version starting with champion_prefix, no shadow suffix), pre-tip runs."""
    a = []
    md = md[md["model_version"].str.startswith(champion_prefix) & ~md["model_version"].str.contains(r"\+m7-rates-", regex=True)]
    pt = _window(md, metric="point", segment="all", mode="pretip")
    win = cfg["window_days"]
    refkey = max((k for k in cfg["mae_reference"] if champion_prefix.startswith(k)), key=len, default=None)
    refs = cfg["mae_reference"][refkey] if refkey and not frozen(day, cfg) else {}
    for s, g in pt.groupby("stat"):
        n = g["n"].sum()
        if n < cfg["min_n"]:
            continue
        bias = g["sum_err"].sum() / n
        sd = float(np.sqrt(max(g["sum_sq"].sum() / n - bias ** 2, 1e-12)))
        mae = g["sum_abs"].sum() / n
        if abs(bias) > 0.5 * sd:
            a.append(dict(kind="bias", stat=s, severity="alert", value=bias, threshold=0.5 * sd, action="forced retrain",
                          message=f"{s.upper()} {win}-day bias {bias:+.2f} > 0.5 SD ({sd:.2f}), n {n}"))
        elif abs(bias) > 3 * sd / np.sqrt(n) and abs(bias) > 0.1 * sd:
            a.append(dict(kind="bias", stat=s, severity="warn", value=bias, threshold=0.1 * sd,
                          message=f"{s.upper()} {win}-day bias {bias:+.2f} (t {bias / (sd / np.sqrt(n)):.1f}), n {n}"))
        ref = refs.get(s)
        if ref and mae > ref * cfg["mae_ratio_warn"]:
            a.append(dict(kind="mae", stat=s, severity="warn", value=mae, threshold=ref * cfg["mae_ratio_warn"],
                          message=f"{s.upper()} {win}-day MAE {mae:.2f} vs backtest {ref:.2f}"))
    ds = _window(md, metric="dist", segment="all", mode="pretip")
    for s, g in ds.groupby("stat"):
        n = g["n"].sum()
        if n < cfg["min_n"]:
            continue
        c50, c80 = g["hit50"].sum() / n, g["hit80"].sum() / n
        if not 0.75 <= c80 <= 0.85:
            a.append(dict(kind="cov80", stat=s, severity="alert", value=c80, threshold=0.75 if c80 < 0.75 else 0.85,
                          action="forced retrain / recalibration", message=f"{s.upper()} 80% coverage {c80:.1%} outside 75-85%, n {n}"))
        elif abs(c80 - 0.8) > cfg["coverage_pp"]:
            a.append(dict(kind="cov80", stat=s, severity="warn", value=c80, threshold=cfg["coverage_pp"],
                          message=f"{s.upper()} 80% coverage {c80:.1%} (target 80% +- {cfg['coverage_pp']:.0%}), n {n}"))
        if abs(c50 - 0.5) > cfg["coverage_pp"]:
            a.append(dict(kind="cov50", stat=s, severity="warn", value=c50, threshold=cfg["coverage_pp"],
                          message=f"{s.upper()} 50% coverage {c50:.1%} (target 50% +- {cfg['coverage_pp']:.0%}), n {n}"))
        if s in cfg["mean_bias_watch"]:
            mb = g["sum_err"].sum() / n
            if abs(mb) > cfg["mean_bias_watch"][s]:
                a.append(dict(kind="dist_mean_bias", stat=s, severity="warn", value=mb, threshold=cfg["mean_bias_watch"][s],
                              message=f"{s.upper()} distribution mean bias {mb:+.2f} (backtest about -0.08 PTS / -0.10 PRA)"))
    pr = _window(md, metric="prob", mode="pretip")
    for seg, g in pr.groupby("segment"):
        n = g["n"].sum()
        if n < cfg["min_n"]:
            continue
        bins = g.groupby("level")[["n", "sum_p", "sum_y"]].sum()
        ece = float((bins["sum_p"] - bins["sum_y"]).abs().sum() / n)
        big = bins[(bins["n"] >= cfg["min_bin_n"]) & ((bins["sum_p"] - bins["sum_y"]).abs() / bins["n"] > cfg["reliability_pp"])]
        if len(big) or ece > cfg["ece_warn"]:
            worst = ((big["sum_y"] - big["sum_p"]) / big["n"]).abs().idxmax() if len(big) else None
            a.append(dict(kind="reliability", stat=seg, severity="warn", value=ece, threshold=cfg["ece_warn"],
                          message=f"P({seg}) ECE {ece:.3f}" + (f"; decile {worst}: predicted {bins.loc[worst, 'sum_p'] / bins.loc[worst, 'n']:.2f}"
                                                               f" vs observed {bins.loc[worst, 'sum_y'] / bins.loc[worst, 'n']:.2f}" if worst is not None else "")))
    pp = _window(md, metric="pplay")
    for (mode, stt), g in pp.groupby(["mode", "level"]):
        n = g["n"].sum()
        if stt not in ("Probable", "Questionable", "Doubtful") or n < cfg["min_pplay_n"]:
            continue
        d = (g["sum_p"].sum() - g["sum_y"].sum()) / n
        if abs(d) > cfg["pplay_pp"]:
            a.append(dict(kind="pplay", stat=f"{stt}/{mode}", severity="warn", value=d, threshold=cfg["pplay_pp"],
                          message=f"P(play) {stt} at {mode}: mean P {g['sum_p'].sum() / n:.3f} vs played {g['sum_y'].sum() / n:.3f}, n {n}"))
    return a + extra


def staleness(store, day: dt.date, cfg: dict) -> list[dict]:
    """Monthly retrain / quarterly audit reminders (they run on the home PC)."""
    from nbaprops import artifacts
    a = []
    if day >= dt.date.fromisoformat(cfg["season_start"]):
        try:
            root = os.environ.get("NBAPROPS_MODEL_DIR")
            _, meta = artifacts.load(artifacts.LocalArtifacts(Path(root)) if root else artifacts.SupabaseArtifacts(), "minutes", [])
            through = dt.date.fromisoformat(str(meta.get("data_through"))[:10])
            last_game = max(through, dt.date.fromisoformat(cfg["season_start"]) - dt.timedelta(days=1))
            age = (day - last_game).days
            if age > cfg["retrain_days"]:
                a.append(dict(kind="retrain_due", stat="minutes", severity="warn", value=age, threshold=cfg["retrain_days"],
                              action="run scripts.monthly_retrain on the home PC",
                              message=f"M6 champion {meta.get('version')} has no data after {through} ({age} days into play)"))
        except Exception as e:  # noqa: BLE001
            log.warning("champion staleness not checked: %s", e)
    reg = json.loads((REF / "feature_registry.json").read_text())
    last = reg.get("last_audit")
    if last and (day - dt.date.fromisoformat(last)).days > cfg["audit_days"]:
        a.append(dict(kind="audit_due", stat="features", severity="warn", value=(day - dt.date.fromisoformat(last)).days,
                      threshold=cfg["audit_days"], action="run scripts.feature_audit on the home PC",
                      message=f"quarterly feature re-audit due (last {last})"))
    return a


def alert_rows(found: list[dict], open_alerts: pd.DataFrame, day: dt.date, now_utc) -> pd.DataFrame:
    """Upsert rows: new / still-open alerts (last_seen = today) and resolutions of open alerts that cleared."""
    rows, seen = [], set()
    old = open_alerts.set_index("alert_key") if len(open_alerts) else pd.DataFrame()
    for f in found:
        key = f"{f['kind']}:{f['stat']}"
        seen.add(key)
        first = old.loc[key, "first_seen"] if key in old.index and old.loc[key, "status"] == "open" else day.isoformat()
        rows.append({"alert_key": key, "kind": f["kind"], "stat": f["stat"], "severity": f["severity"], "status": "open",
                     "first_seen": str(first)[:10], "last_seen": day.isoformat(), "resolved_on": None,
                     "value": float(f["value"]), "threshold": float(f["threshold"]), "message": f["message"],
                     "action": f.get("action"), "updated_utc": now_utc.isoformat(timespec="seconds")})
    for key, r in (old.iterrows() if len(old) else []):
        if r["status"] == "open" and key not in seen:
            rows.append({**r.to_dict(), "alert_key": key, "status": "resolved", "resolved_on": day.isoformat(),
                         "updated_utc": now_utc.isoformat(timespec="seconds")})
    return pd.DataFrame(rows)


# ------------------------------------------------------------------ 5. live recalibration window
def recal_payload(dg: pd.DataFrame, m6: pd.DataFrame, cfg: dict) -> dict | None:
    """dg: pre-tip dist_grades of the window (pit_raw); m6: matching rows with m6_x10 and act_min."""
    dates = sorted(dg["game_date"].astype(str).unique())[-cfg["recal_window_dates"]:]
    w = dg[dg["game_date"].astype(str).isin(dates)]
    if len(dates) < cfg["recal_min_dates"] or len(w) < cfg["recal_min_rows"]:
        return None
    knots = np.linspace(0, 1, 21)
    raw = np.stack(w["pit_raw"].map(_arr)) / 10000
    maps = {s: (np.searchsorted(np.sort(raw[:, i]), knots, side="right") / len(raw)).tolist() for i, s in enumerate(STATS)}
    mm = m6[m6["game_date"].astype(str).isin(dates)]
    q = np.stack(mm["m6_x10"].map(_arr)) / 10
    a = mm["act_min"].to_numpy(float)
    ul = (a - q[:, 1]) / np.maximum(q[:, 1] - q[:, 0], 0.5)
    uh = (a - q[:, 1]) / np.maximum(q[:, 2] - q[:, 1], 0.5)
    return {"c_lo": float(-np.quantile(ul, 0.1)), "c_hi": float(np.quantile(uh, 0.9)), "knots": knots.tolist(),
            "maps": maps, "window": {"from": dates[0], "through": dates[-1], "game_dates": len(dates), "rows": len(w)}}


# ------------------------------------------------------------------ nightly entry point
def nightly(store, day: dt.date, proj: pd.DataFrame, grades: pd.DataFrame, now_utc, live: bool = True) -> dict[str, str]:
    """Runs every step; each failure is logged and reported, never raised (the overnight job must finish).
    live=False (replays, local store): the same steps on replay rows, for plumbing checks."""
    cfg = config()
    kind = "live" if live else "replay"
    info: dict[str, str] = {}
    gids = sorted(set(grades["game_id"])) if len(grades) else []
    dists, dg = pd.DataFrame(), pd.DataFrame()
    try:
        if gids:
            dists = store.read("projection_dists", "*", {"game_id": f"in.({','.join(gids)})"})
        dg = grade_dists(dists, proj, grades, store, now_utc, kind)
        keep = dg[dg["mode"] == "pretip"] if len(dg) else dg       # stored: pre-tip only (recalibration window)
        store.upsert("dist_grades", keep)
        info["distributions graded"] = f"{len(dg)} player-games ({len(keep)} pre-tip stored)"
    except Exception as e:  # noqa: BLE001
        log.exception("distribution grading failed")
        info["distributions graded"] = f"failed ({type(e).__name__}: {e})"
    try:
        md = daily_rows(proj, grades, dg, dists, now_utc, kind)
        store.upsert("monitor_daily", md)
        info["error analysis"] = f"{len(md)} segment rows"
    except Exception as e:  # noqa: BLE001
        log.exception("error analysis failed")
        info["error analysis"] = f"failed ({type(e).__name__}: {e})"
    since = (day - dt.timedelta(days=cfg["window_days"] - 1)).isoformat()
    try:
        win = store.read("monitor_daily", "*", {"game_date": f"gte.{since}"})
        champ = proj.loc[proj["run_kind"] == kind, "model_version"] if len(proj) else pd.Series(dtype=str)
        prefix = champ.mode().iloc[0].split("@")[0] if len(champ) else "structural-v1"
        found = drift_alerts(win, day, prefix, cfg, staleness(store, day, cfg)) if len(win) else staleness(store, day, cfg)
        found += challenger(store, day, cfg, info, kind)
        old = store.read("model_alerts", "*", {"status": "eq.open"})
        rows = alert_rows(found, old, day, now_utc)
        store.upsert("model_alerts", rows)
        n_open = int((rows["status"] == "open").sum()) if len(rows) else 0
        info["drift monitors"] = f"{n_open} open alerts ({sum(f['severity'] == 'alert' for f in found)} at spec alert level)"
        info["_alerts"] = rows[rows["status"] == "open"].to_dict("records") if len(rows) else []
    except Exception as e:  # noqa: BLE001
        log.exception("drift monitors failed")
        info["drift monitors"] = f"failed ({type(e).__name__}: {e})"
    try:
        since_r = (day - dt.timedelta(days=cfg["recal_window_dates"] * 2)).isoformat()
        hist = store.read("dist_grades", "run_id,game_id,player_key,game_date,pit_raw", {"game_date": f"gte.{since_r}"})
        pl = None
        if len(hist):
            dd = store.read("projection_dists", "run_id,game_id,player_key,m6_x10",
                            {"run_id": f"in.({','.join(sorted(set(hist['run_id'])))})"})
            gg = store.read("grades", "run_id,game_id,player_key,act_min", {"run_id": f"in.({','.join(sorted(set(hist['run_id'])))})"})
            m6 = hist.merge(dd, on=["run_id", "game_id", "player_key"]).merge(gg, on=["run_id", "game_id", "player_key"])
            pl = recal_payload(hist, m6.dropna(subset=["m6_x10", "act_min"]), cfg)
        if pl:
            store.upsert("sim_recal", pd.DataFrame([{"asof_date": day.isoformat(), "payload": pl,
                                                     "computed_utc": now_utc.isoformat(timespec="seconds")}]))
            info["recalibration window"] = f"live {pl['window']['from']} to {pl['window']['through']} ({pl['window']['rows']} rows)"
        else:
            info["recalibration window"] = "backtest window (not enough live game dates yet)"
    except Exception as e:  # noqa: BLE001
        log.exception("recalibration window failed")
        info["recalibration window"] = f"failed ({type(e).__name__}: {e})"
    return info


def challenger(store, day: dt.date, cfg: dict, info: dict, kind: str = "live") -> list[dict]:
    """Nightly champion / challenger scoring of the M7 shadow (scripts/shadow_report rule) -> challenger_status."""
    from scripts import shadow_report as sr
    since = (day - dt.timedelta(days=cfg["shadow_lookback_days"])).isoformat()
    g = store.read("grades", "*", {"game_date": f"gte.{since}"})
    if not len(g) or not g["run_kind"].str.endswith("shadow").any():
        info["challenger"] = "no shadow grades"
        return []
    m = sr.pairs(g)
    m = m[m["run_kind_c"] == kind]
    if not len(m):
        info["challenger"] = "no paired live grades"
        return []
    res = sr.evaluate(m)
    fr = frozen(day, cfg)
    decision = ("eligible (user decides)" if res["pass"] and not fr else
                "frozen (season-start freeze)" if res["pass"] else "keep champion")
    store.upsert("challenger_status", pd.DataFrame([{
        "challenger": "m7-rates", "asof_date": day.isoformat(), "days": res["days"], "n": res["n"], "overall": res["overall"],
        "p_value": res["p"], "worse_stats": ",".join(res["worse"]), "checks": res["checks"], "decision": decision,
        "computed_utc": dt.datetime.now(dt.timezone.utc).isoformat(timespec="seconds")}]))
    info["challenger"] = (f"M7 shadow: {res['days']} days, {res['n']:,} player-games, overall {res['overall']:.4f} "
                          f"(p {res['p']:.3f}) -> {decision}")
    if res["pass"] and not fr:
        return [dict(kind="challenger", stat="m7-rates", severity="info", value=res["overall"], threshold=1.0,
                     action="review scripts.shadow_report; promote only on the user's go",
                     message=f"M7 passes the promotion rule ({res['days']} days, {res['n']:,} player-games)")]
    return []


def summary_md(info: dict) -> str:
    al = info.get("_alerts") or []
    if not al:
        return ""
    out = ["", "**Model alerts (open)**", "", "| severity | alert | since | detail | action |", "|---|---|---|---|---|"]
    for a in sorted(al, key=lambda a: {"alert": 0, "warn": 1}.get(a["severity"], 2)):
        out.append(f"| {a['severity']} | {a['alert_key']} | {a['first_seen']} | {a['message']} | {a.get('action') or ''} |")
    return "\n".join(out) + "\n"
