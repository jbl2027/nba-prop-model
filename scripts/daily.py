"""Daily pipeline entry point (GitHub Actions cron, manual dispatch, or local dry runs).

    python -m scripts.daily --mode auto                         # cron: whatever is due and not yet done
    python -m scripts.daily --mode morning --date 2026-10-20    # explicit live run
    python -m scripts.daily --mode pretip --date 2025-10-21 --replay --store local   # replay as if live

Modes:
  overnight  ingest the target date's box scores (+2 days catch-up, + open data-quality retries) through
             the quality gate, recompute team context, grade every stored projection version for them.
             Default target: yesterday (ET).
  early      same as morning, right after overnight (from 3 AM ET), so the slate has projections before
             morning. Display only: edges are flagged and tracked from morning / pre-tip (sql/007).
  morning    rosters, injury report, spread/total snapshot, projections (~10 AM ET).
  pretip     same again (~5:30 PM ET) as a new version; games that already tipped are skipped.
Every run writes a pipeline_runs row and a Markdown summary ($GITHUB_STEP_SUMMARY when on Actions).
--mode auto (hourly cron) runs every mode that is due on the ET clock and has not yet succeeded for its date:
overnight from 03:00 (yesterday's games, first), early 03:00-09:44 (once overnight has succeeded), morning
09:45-16:59, pretip from 17:00 (--force reruns).
Replays simulate the as-of time (early 06:00, morning 10:00, pretip 17:30, overnight 05:00 next day ET) and use only
data knowable then; --store local writes to data/pipeline/<kind>/ and never touches Supabase.
"""
from __future__ import annotations

import argparse
import datetime as dt
import logging
import os
import sys
import traceback
from pathlib import Path

import pandas as pd

from nbaprops import db, flags, quality, rawstore
from nbaprops.pipeline import inputs, overnight, projector, summary
from nbaprops.pipeline.inputs import ET
from nbaprops.pipeline.store import LocalStore, SupabaseStore
from nbaprops.sources import espn
from nbaprops import tables

log = logging.getLogger("daily")
ROOT = Path(__file__).resolve().parents[1]
# ET clock: a mode is due from its start time until it has succeeded for the date (GitHub cron fires hourly
# and is often 1-4 h late, so there are no narrow windows). Early is skipped once morning is due, morning once
# pretip is. Dict order = run order.
WINDOWS = {"overnight": (dt.time(3, 0), dt.time(23, 59)), "early": (dt.time(3, 0), dt.time(9, 44)),
           "morning": (dt.time(9, 45), dt.time(16, 59)), "pretip": (dt.time(17, 0), dt.time(23, 59))}
REPLAY_ASOF = {"early": dt.time(6, 0), "morning": dt.time(10, 0), "pretip": dt.time(17, 30), "overnight": dt.time(5, 0)}
MAX_NEW_BIOS = 80


def due_modes(now_et: dt.datetime, done) -> list[tuple[str, dt.date]]:
    """(mode, target date) still due at now_et, in run order; done(date, mode) -> already succeeded.
    Overnight (yesterday's games) runs first so the slate projections see last night's box scores; early waits for
    it (due only when overnight already succeeded or runs first in this same run)."""
    today, t = now_et.date(), now_et.time()
    targets = {"overnight": today - dt.timedelta(days=1), "early": today, "morning": today, "pretip": today}
    due = [(m, targets[m]) for m, (a, b) in WINDOWS.items() if a <= t <= b and not done(targets[m], m)]
    if ("early", today) in due and ("overnight", targets["overnight"]) not in due             and not done(targets["overnight"], "overnight"):
        due.remove(("early", today))
    return due


def replay_asof(mode: str, date: dt.date) -> dt.datetime:
    day = date + dt.timedelta(days=1) if mode == "overnight" else date
    return dt.datetime.combine(day, REPLAY_ASOF[mode], ET).astimezone(dt.timezone.utc)


def already_done(store, date: dt.date, mode: str) -> bool:
    try:
        runs = store.read("pipeline_runs", "run_id,status",
                          {"target_date": f"eq.{date}", "mode": f"eq.{mode}", "run_kind": "eq.live"})
    except Exception:  # noqa: BLE001 - a missing table must not stop the run
        return False
    return bool(len(runs) and (runs["status"] == "ok").any())


def scheduled_game(g: dict) -> dict:
    return {"game_id": g["espn_game_id"], "nba_game_id": None, "season": g["season"], "season_type": g["season_type"],
            "game_date": g["game_date"], "tip_utc": g["tip_utc"], "home": g["home"], "away": g["away"],
            "home_score": None, "away_score": None, "n_ot": None,
            "venue_id": g.get("venue_id") if flags.VENUE else None,
            "neutral_site": g.get("neutral_site") if flags.VENUE else None,
            "nba_cup_final": False}


def cached_summary(gid: str) -> dict:
    return rawstore.cached("espn/summary", gid, lambda: espn.summary(gid))


# ------------------------------------------------------------------ morning / pretip
def run_slate(store, run: dict, live: bool, now_utc: dt.datetime) -> tuple[str, dict]:
    target = dt.date.fromisoformat(run["target_date"])
    # games that tipped before the as-of time are skipped; test runs project everything. Replays too with
    # NBAPROPS_REPLAY_FIDELITY or a model flag (a replayed game that already tipped is also in the history, which the
    # M6 / M7 feature assembly cannot take); all flags off = main (replays keep every game)
    skip_tipped = live or flags.REPLAY_FIDELITY or flags.MINUTES_MODEL == "lgbm" or flags.RATES_SHADOW
    games = [g for g in inputs.slate(target)
             if run["run_kind"] == "test" or not skip_tipped or pd.Timestamp(g["tip_utc"]) > pd.Timestamp(run["asof_utc"])]
    info: dict[str, str] = {}
    if flags.active():
        info["flags"] = ", ".join(f"{k.removeprefix('NBAPROPS_')}={v}" for k, v in flags.active().items())
    if not games:
        info["slate"] = "no games left to project"
        return summary.slate_md(run, pd.DataFrame(), [], info), {"games": 0}
    teams = sorted({t for g in games for t in (g["home"], g["away"])})
    info["slate"] = f"{len(games)} games ({', '.join(sorted({g['season_type'] for g in games}))})"
    e2n, n2e = inputs.crosswalk()

    get_summary = (lambda gid: espn.summary(gid)) if live else cached_summary
    roster = inputs.live_rosters(teams) if live else inputs.box_rosters([g["espn_game_id"] for g in games], get_summary)
    roster = roster.drop_duplicates(["team", "espn_player_id"])
    info["rosters"] = f"{len(roster)} players, {roster['team'].nunique()} teams ({roster['source'].iloc[0]})"

    asof_et = pd.Timestamp(run["asof_utc"]).tz_convert(ET).to_pydatetime()
    report = inputs.latest_report(asof_et, asof_et - dt.timedelta(hours=30))
    hist_games, hist_pg = projector.load_history(store, run["asof_utc"])
    if not live and flags.REPLAY_FIDELITY:   # replay: inactive players are missing from the box listing
        n0 = len(roster)
        roster = inputs.add_report_players(roster, report, target, hist_pg, hist_games, games[0]["season"])
        info["rosters"] += f" + {len(roster) - n0} report-only players"
    roster, rep = inputs.injury_status(roster, target, now_utc, live, report)
    n_off = int((roster["injury_source"] == "official_report").sum())
    n_espn = int((roster["injury_source"] == "espn_roster").sum())
    rep_ts = report[0][0].report_ts if report[0] else None
    info["injury report"] = (f"official {rep_ts} ET: {len(rep)} rows for this date, {n_off} matched to rosters"
                             if rep_ts else "no official report published yet")
    if live:
        info["injury fallback"] = f"ESPN roster flags used for {n_espn} players (teams without official rows)"

    lines = inputs.line_snapshots(games, live, get_summary)
    info["spreads/totals"] = (f"{len(lines)}/{len(games)} games" + ("" if live else " (ESPN closing line: known leak)"))

    bios = projector.load_bios(store, e2n)
    if live:   # ESPN bios for roster players we have never seen (rookies, two-ways)
        keys = set(bios["player_key"])
        new = [e for e in roster["espn_player_id"] if (str(e2n[e]) if e in e2n else f"e:{e}") not in keys]
        fetched = []
        for e in new[:MAX_NEW_BIOS]:
            try:
                fetched.append({**tables.player_bio(espn.athlete(e)), "fetched_at_utc": now_utc.isoformat()})
            except Exception as ex:  # noqa: BLE001
                log.warning("no ESPN bio for %s: %s", e, ex)
        if fetched:
            store.upsert("espn_bios", pd.DataFrame(fetched))
            bios = projector.load_bios(store, e2n)
        info["new player bios"] = f"{len(fetched)} fetched"

    info["history"] = f"{len(hist_pg):,} player-games through {hist_games['game_date'].max()}"
    mm = None
    if projector.MINUTES_MODEL == "lgbm":
        from nbaprops import artifacts
        from nbaprops.pipeline.minutes_live import MinutesModel
        root = os.environ.get("NBAPROPS_MODEL_DIR")      # local artifacts (dry runs); default Supabase Storage
        mm = MinutesModel(artifacts.LocalArtifacts(Path(root)) if root else None)
        info["minutes model"] = f"lgbm {mm.meta.get('version')} (data through {mm.meta.get('data_through')})"
        run["model_version"] = run["model_version"].replace("structural-v1", f"structural-v1+min-m6-{mm.meta.get('version')}", 1)
    rm, rctx = None, None
    if projector.RATES_SHADOW:     # Milestone 7 in shadow mode: a failure never blocks the champion
        try:
            from nbaprops import artifacts
            from nbaprops.pipeline.rates_live import RatesModel, load_context
            root = os.environ.get("NBAPROPS_MODEL_DIR")
            rm = RatesModel(artifacts.LocalArtifacts(Path(root)) if root else None)
            rctx = load_context(store, games[0]["season"])
        except Exception as e:  # noqa: BLE001
            log.exception("M7 shadow model not loaded")
            info["M7 shadow"] = f"not run ({type(e).__name__}: {e})"
    try:
        proj = projector.project_slate(hist_games, hist_pg, bios, games, roster, e2n, projector.load_params(), lines,
                                       mm, rm, rctx)
    except Exception as e:  # noqa: BLE001
        if rm is None:
            raise
        log.exception("M7 shadow features failed; projecting the champion without it")
        info["M7 shadow"] = f"failed ({type(e).__name__}: {e})"
        rm = None
        proj = projector.project_slate(hist_games, hist_pg, bios, games, roster, e2n, projector.load_params(), lines, mm)
    if flags.PPLAY == "m5":     # Milestone 5 P(play) for report-listed players
        from nbaprops import pplay
        prior = pplay.prior_statuses(store, hist_games, games[0]["season"], replay=not live)
        roster = pplay.apply(roster, proj, games, hist_games, prior, pplay.Model())
        info["P(play)"] = f"M5 hours-aware model for {int((roster['pplay_source'] == 'm5').sum())} report-listed players"
    out = projector.finalize(proj, roster, games, lines, run)
    dists = pd.DataFrame()
    if flags.SIM and mm is not None:   # Milestone 8 distributions (stored in projection_dists, sql/008)
        try:
            from nbaprops.pipeline import sim_live
            dists, secs = sim_live.run(out, proj)
            info["distributions"] = f"{len(dists)} players x 10,000 draws in {secs:.1f} s"
        except Exception as e:  # noqa: BLE001
            log.exception("simulation failed")
            info["distributions"] = f"failed ({type(e).__name__}: {e})"
    shadow = pd.DataFrame()
    if rm is not None:
        from nbaprops.pipeline.rates_live import COMP, shadow_rows
        m7 = proj[["game_id", "player_key"] + [f"m7_r_{c}" for c in COMP]].drop_duplicates(["game_id", "player_key"])
        shadow = shadow_rows(out, m7, rm.meta.get("version", "?"))
        info["M7 shadow"] = (f"rates {rm.meta.get('version')} (data through {rm.meta.get('data_through')}): "
                             f"{len(shadow)} rows, run_kind {shadow['run_kind'].iloc[0] if len(shadow) else '-'}")
    shadow_dists = pd.DataFrame()
    if len(shadow) and flags.SIM and mm is not None:   # M7 shadow distributions (2026-11-08, user): same simulator and
        try:                                           # seed as the champion, so the 11/20 check compares edges too
            from nbaprops.pipeline import sim_live
            shadow_dists, ssecs = sim_live.run(shadow, proj)
            info["M7 shadow"] += f"; distributions {len(shadow_dists)} in {ssecs:.1f} s"
        except Exception as e:  # noqa: BLE001 - never blocks the champion
            log.exception("shadow simulation failed")
            info["M7 shadow"] += f"; distributions failed ({type(e).__name__}: {e})"

    r = roster.merge(proj.drop_duplicates(["team", "espn_player_id"])[["team", "espn_player_id", "prev_team",
                                                                       "team_changer"]],
                     on=["team", "espn_player_id"], how="left")
    r = r.assign(snapshot_date=run["target_date"], run_id=run["run_id"],
                 nba_player_id=r["espn_player_id"].map(e2n).astype("Int64"))
    store.upsert("rosters", r[["snapshot_date", "team", "espn_player_id", "nba_player_id", "player_name", "position",
                               "jersey", "espn_injury_status", "espn_injury_date", "prev_team", "team_changer",
                               "source", "run_id", "fetched_at_utc"]])
    if len(rep):
        store.upsert("injury_reports", rep.assign(nba_player_id=rep["espn_player_id"].map(e2n).astype("Int64"),
                                                  fetched_at_utc=now_utc.isoformat()))
    if live:   # slate games as scheduled rows (no score) so line snapshots satisfy the games FK;
        known = store.read("games", "game_id", {"game_id": f"in.({','.join(g['espn_game_id'] for g in games)})"})
        new = [g for g in games if g["espn_game_id"] not in set(known.get("game_id", []))]
        if new:    # overnight ingest later overwrites them with the final rows
            store.upsert("games", pd.DataFrame([scheduled_game(g) for g in new]))
    if len(lines) and live:
        store.upsert("game_lines", lines)
    store.upsert("projections", out)
    if len(shadow):
        store.upsert("projections", shadow)
    if len(dists):
        try:
            store.upsert("projection_dists", sim_live.rows(dists, out, run))
        except RuntimeError as e:     # table missing until sql/008 is applied
            log.warning("projection_dists not written: %s", e)
            info["distributions"] += " (not stored: apply sql/008_distributions.sql)"
    if len(shadow_dists):          # shadow run_id (~m7): the edge / dashboard views only read run_kind 'live' versions
        try:
            store.upsert("projection_dists", sim_live.rows(shadow_dists, shadow, {"run_id": shadow["run_id"].iloc[0]}))
        except Exception as e:  # noqa: BLE001
            log.warning("shadow projection_dists not written: %s", e)
            info["M7 shadow"] += f" (distributions not stored: {type(e).__name__})"
    tc = out.drop_duplicates("player_key")
    info["team changers"] = f"{int(tc['team_changer'].sum())} players in their first 15 games with a new team"
    return summary.slate_md(run, out, games, info), {"games": len(games), "players": int(out["player_key"].nunique()),
                                                     "rows": len(out), **info}


# ------------------------------------------------------------------ overnight
def run_overnight(store, run: dict, live: bool, now_utc: dt.datetime) -> tuple[str, dict]:
    target = dt.date.fromisoformat(run["target_date"])
    e2n, n2e = inputs.crosswalk()
    games = overnight.games_to_ingest(store, target, now_utc)
    info = {"cdn.nba.com fallback": "available" if quality.cdn_available() else "unavailable (403): flag only"}
    frames = overnight.ingest(store, games, e2n, n2e)
    g = frames["games"]
    for t in ("games", "player_games", "team_games", "game_lines", "data_quality"):
        store.upsert(t, frames[t])
    store.upsert("team_context", overnight.team_context_for(store, g))
    dq = frames["data_quality"]
    info["games ingested"] = f"{len(g)} ({', '.join(f'{k} {v}' for k, v in g['season_type'].value_counts().items())})" if len(g) else "0"
    info["player-games"] = f"{len(frames['player_games'])}, flagged {int(frames['player_games']['dq_flag'].sum()) if len(g) else 0}"
    info["data quality"] = (f"{len(dq)} issues ({int((dq['status'] == 'open').sum())} open)" if len(dq) else "clean")

    proj = store.read("projections", "*", {"game_id": f"in.({','.join(g['game_id'])})"}) if len(g) else pd.DataFrame()
    if len(proj) and not live:   # a replay grades only replay projections (and their M7 shadow rows)
        proj = proj[proj["run_kind"].isin(("replay", "replay_shadow"))]
    grades = overnight.grade(proj, frames["player_games"], now_utc) if len(proj) else pd.DataFrame()
    store.upsert("grades", grades)
    info["projections graded"] = f"{len(grades)} rows from {proj['run_id'].nunique() if len(proj) else 0} versions"
    if len(g):   # season-average baseline for the dashboard accuracy view (needs sql/003)
        hist_games, hist_pg = projector.load_history(store, now_utc)
        base = overnight.season_avg_baseline(hist_games, hist_pg, g["game_id"], now_utc)
        try:
            store.upsert("baseline_preds", base)
            info["season-avg baseline"] = f"{len(base)} player-games"
        except RuntimeError as e:
            log.warning("baseline_preds not written: %s", e)
            info["season-avg baseline"] = "not written (apply sql/003_dashboard_views.sql)"
    extra = ""
    if flags.MONITOR:     # Milestone 9 learning loop (never fails the overnight job)
        from nbaprops import monitor
        mon = monitor.nightly(store, dt.date.fromisoformat(run["target_date"]), proj, grades, now_utc, live)
        extra = monitor.summary_md(mon)
        info.update({k: v for k, v in mon.items() if not k.startswith("_")})
    return summary.overnight_md(run, info, grades, dq) + extra, {"games": len(g), "graded": len(grades), **info}


def run_one(mode: str, target: dt.date, args, started: dt.datetime, store, live: bool) -> str:
    asof = started if live else replay_asof(mode, target)
    kind = "replay" if not live else ("test" if args.include_started else "live")
    run = {"run_id": f"{target}_{mode}_{kind}_{started:%Y%m%dT%H%M%SZ}", "run_kind": kind, "mode": mode,
           "target_date": target.isoformat(), "asof_utc": asof, "started_utc": started,
           "model_version": projector.model_version()}
    status, md, meta = "ok", "", {}
    try:
        fn = run_overnight if mode == "overnight" else run_slate
        md, meta = fn(store, run, live, asof)
    except Exception:  # noqa: BLE001 - record the failure, then fail the job
        status = "failed"
        md = f"## {mode} {target} FAILED\n\n```\n{traceback.format_exc()[-3000:]}\n```\n"
        log.exception("run failed")
    run_row = {**run, "finished_utc": dt.datetime.now(dt.timezone.utc), "status": status, "summary": meta}
    try:
        store.upsert("pipeline_runs", pd.DataFrame([run_row]))
    except Exception:  # noqa: BLE001
        log.exception("could not write pipeline_runs")
    for path in filter(None, [os.environ.get("GITHUB_STEP_SUMMARY"), args.summary_file]):
        with open(path, "a", encoding="utf-8") as f:
            f.write(md + "\n")
    print(md)
    return status


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--mode", default="auto", help="auto | overnight | early | morning | pretip, or a comma list run in order")
    ap.add_argument("--date", help="ET slate date (overnight: the date to ingest); default today / yesterday")
    ap.add_argument("--replay", action="store_true", help="simulate a past date as if live")
    ap.add_argument("--include-started", action="store_true",
                    help="live sources, but also project games that already tipped (run_kind=test; for checks)")
    ap.add_argument("--store", default="supabase", choices=["supabase", "local"])
    ap.add_argument("--local-dir", default=None)
    ap.add_argument("--force", action="store_true")
    ap.add_argument("--summary-file", default=None)
    args = ap.parse_args()
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s %(message)s")

    started = dt.datetime.now(dt.timezone.utc)
    live = not args.replay
    if not live and not args.date:
        sys.exit("--replay needs --date")
    kind = "live" if live else "replay"
    if args.mode == "auto" and not live:
        sys.exit("--replay needs explicit --mode")
    if args.mode != "auto":
        bad = set(args.mode.split(",")) - set(WINDOWS)
        if bad:
            sys.exit(f"unknown mode(s): {bad}")
    if args.store == "supabase" and not db.exists("pipeline_runs"):
        sys.exit("Supabase pipeline tables missing: apply sql/002_daily_pipeline.sql in the SQL editor first")
    sup = SupabaseStore()
    store = sup if args.store == "supabase" else LocalStore(Path(args.local_dir or ROOT / "data" / "pipeline" / kind), sup)
    now_et = started.astimezone(ET)
    if args.mode == "auto":
        todo = due_modes(now_et, (lambda d, m: False) if args.force else (lambda d, m: already_done(store, d, m)))
        if not todo:
            log.info("nothing due at %s ET", now_et.strftime("%H:%M"))
            return
        log.info("due: %s", ", ".join(f"{m} {d}" for m, d in todo))
    else:
        default = {"overnight": now_et.date() - dt.timedelta(days=1)}
        todo = [(m, dt.date.fromisoformat(args.date) if args.date else default.get(m, now_et.date()))
                for m in args.mode.split(",")]
    statuses = []
    for i, (m, d) in enumerate(todo):
        if m == "early" and args.mode == "auto" and "failed" in statuses:   # overnight failed: no stale-history early run
            log.warning("early %s skipped: overnight failed in this run", d)
            continue
        statuses.append(run_one(m, d, args, dt.datetime.now(dt.timezone.utc) if i else started, store, live))
    if "failed" in statuses:
        sys.exit(1)


if __name__ == "__main__":
    main()
