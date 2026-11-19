"""NCAAM data jobs (sql/028). Data only: the game-line model comes later.

    python -m scripts.ncaab daily [--days 7]                 scores, team box scores, crosswalk, event matching
    python -m scripts.ncaab backfill --seasons 2019-2027     history (home PC, resumable): sportsdataverse schedules +
                                                             team box scores, ESPN pregame lines per game, -> Supabase
    python -m scripts.ncaab status                           row counts, mapping coverage, last fetches
    python -m scripts.ncaab predict [--date D] [--dry-run]   M4 model predictions for today's games -> ncaab_predictions
                                                             (ncaab_model.yml, dispatched by ops.ncaab_tick, sql/048)

Seasons are ESPN years (2027 = 2026-27). Historical lines: ESPN summary pickcenter, else core odds (in-game "Live"
providers skipped). They carry no timestamp and are mostly closing lines; core odds often add the opening number.
"""
from __future__ import annotations

import argparse
import datetime as dt
import json
import logging
import sys
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

import pandas as pd
import requests

from nbaprops import db
from nbaprops.ncaab import espn, ingest

ROOT = Path(__file__).resolve().parents[1]
RAW = ROOT / "data" / "raw" / "ncaab"
SDV = "https://github.com/sportsdataverse/sportsdataverse-data/releases/download"
log = logging.getLogger("ncaab")


def cmd_daily(days: int) -> int:
    today = dt.datetime.now(espn.ET).date()
    now = lambda: dt.datetime.now(dt.timezone.utc).isoformat()
    db.upsert("ncaab_runs", pd.DataFrame([{"run_date": str(today), "started_utc": now(), "status": "running"}]), "run_date")
    try:
        info = ingest.run(today, days)
    except Exception as e:                           # noqa: BLE001
        db.upsert("ncaab_runs", pd.DataFrame([{"run_date": str(today), "started_utc": now(), "finished_utc": now(),
                                               "status": "error", "detail": f"{type(e).__name__}: {e}"[:500]}]), "run_date")
        raise
    detail = "; ".join(f"{k}: {v}" for k, v in info.items())
    db.upsert("ncaab_runs", pd.DataFrame([{"run_date": str(today), "started_utc": now(), "finished_utc": now(),
                                           "status": "ok", "detail": detail[:2000]}]), "run_date")
    print(f"NCAAM daily: {detail}")
    return 0


def cmd_predict(day: dt.date, dry_run: bool = False) -> int:
    """M4: the model's margin / total for the day's D1 games (before 10 AM ET; the paper rules run in SQL)."""
    from nbaprops.ncaab import predict
    if not dry_run and db.count("ncaab_runs", run_date=str(day), status="ok") == 0:
        print("NCAAM daily ingest hasn't run today; ingesting first")
        cmd_daily(7)
    df, rt = predict.predict(day, with_ratings=True)
    if len(df):
        print(df.round(2).to_string(index=False))
    print(rt.sort_values("net", ascending=False).head(10).to_string(index=False))
    if dry_run:
        print(f"dry run: {len(df)} predictions, {len(rt)} team ratings not stored")
        return 0
    print(f"stored {predict.store(df)} predictions, {predict.store_ratings(rt)} team ratings for {day}")
    return 0


def daily_due() -> bool:
    """Once per ET day, from 7 AM (called by scripts/lines.py; never blocks the NBA run)."""
    now = dt.datetime.now(espn.ET)
    if now.hour < 7 or not db.exists("ncaab_runs"):
        return False
    return db.count("ncaab_runs", run_date=str(now.date()), status="ok") == 0


# ---------------------------------------------------------------- backfill
def sdv(kind: str, season: int) -> pd.DataFrame:
    name = {"schedule": f"espn_mens_college_basketball_schedules/mbb_schedule_{season}.parquet",
            "team_box": f"espn_mens_college_basketball_team_boxscores/team_box_{season}.parquet"}[kind]
    p = RAW / Path(name).name
    if not p.exists() or season >= current_season():  # the current season is re-downloaded (it grows daily)
        RAW.mkdir(parents=True, exist_ok=True)
        r = requests.get(f"{SDV}/{name}", timeout=300)
        r.raise_for_status()
        p.write_bytes(r.content)
    return pd.read_parquet(p)


def current_season() -> int:
    return espn.season_of(dt.datetime.now(espn.ET).date())


def games_frame(s: pd.DataFrame) -> pd.DataFrame:
    tip = s["start_date"].astype(str)
    out = pd.DataFrame({
        "game_id": s["id"].astype(str), "season": s["season"].astype(int), "season_type": s["season_type"],
        "game_date": [str(espn.et_date(t)) for t in tip], "tip_utc": tip,
        "home_id": s["home_id"].astype(str), "away_id": s["away_id"].astype(str),
        "neutral_site": s["neutral_site"], "conference_game": s["conference_competition"],
        "venue_id": s["venue_id"].astype("string"),
        "home_score": pd.to_numeric(s["home_score"], errors="coerce").astype("Int64"),
        "away_score": pd.to_numeric(s["away_score"], errors="coerce").astype("Int64"),
        "n_ot": (pd.to_numeric(s["status_period"], errors="coerce") - 2).clip(lower=0).astype("Int64"),
        "status": s["status_type_name"], "notes": s["notes_headline"], "source": "sdv"})
    out.loc[out["status"] != "STATUS_FINAL", ["home_score", "away_score", "n_ot"]] = pd.NA
    return out.drop_duplicates("game_id")


def box_frame(b: pd.DataFrame) -> pd.DataFrame:
    num = lambda c: pd.to_numeric(b[c], errors="coerce").astype("Int64") if c in b else pd.Series(pd.NA, index=b.index)
    tov = num("total_turnovers")
    tov = tov.where(tov.notna(), num("turnovers"))
    return pd.DataFrame({
        "game_id": b["game_id"].astype(str), "team_id": b["team_id"].astype(str), "opp_id": b["opponent_team_id"].astype(str),
        "home_away": b["team_home_away"], "pts": num("team_score"), "fgm": num("field_goals_made"),
        "fga": num("field_goals_attempted"), "fg3m": num("three_point_field_goals_made"),
        "fg3a": num("three_point_field_goals_attempted"), "ftm": num("free_throws_made"), "fta": num("free_throws_attempted"),
        "oreb": num("offensive_rebounds"), "dreb": num("defensive_rebounds"), "ast": num("assists"), "stl": num("steals"),
        "blk": num("blocks"), "tov": tov, "pf": num("fouls"), "source": "sdv"}).drop_duplicates(["game_id", "team_id"])


def fetch_lines(game_id: str, season: int) -> list[dict] | None:
    """Summary pickcenter first (seasons to 2022), core odds first from 2023 (where ESPN moved them); each falls back.
    None = a network error and no lines: not cached, so a rerun retries it (a 404 / empty odds list is a real 'none')."""
    def summ():
        return espn.lines_from_summary(game_id, espn.summary(game_id))

    def core():
        try:
            return espn.lines_from_core(game_id, espn.core_odds(game_id))
        except requests.HTTPError:
            return []
    first, second = (core, summ) if season >= 2023 else (summ, core)
    failed = False
    for f in (first, second):
        try:
            out = f()
        except requests.HTTPError:
            out = []
        except Exception as e:                       # noqa: BLE001
            log.debug("%s %s: %s", game_id, f.__name__, e)
            failed, out = True, []
        if out:
            return out
    return None if failed else []


def backfill_lines(season: int, game_ids: list[str], workers: int = 6, retry_empty: bool = False) -> pd.DataFrame:
    cache = RAW / "lines" / f"{season}.jsonl"
    cache.parent.mkdir(parents=True, exist_ok=True)
    done = {}
    if cache.exists():
        for ln in cache.read_text(encoding="utf-8").splitlines():
            r = json.loads(ln)
            done[r["game_id"]] = r["lines"]
    todo = [g for g in game_ids if g not in done or (retry_empty and not done[g])]
    print(f"{season}: lines cached for {len(done):,} games, fetching {len(todo):,}", flush=True)
    with open(cache, "a", encoding="utf-8") as f, ThreadPoolExecutor(workers) as ex:
        for i, (gid, lines) in enumerate(zip(todo, ex.map(lambda g: fetch_lines(g, season), todo)), 1):
            if lines is None:                        # network error: retried on the next run
                continue
            f.write(json.dumps({"game_id": gid, "lines": lines}) + "\n")   # later rows win on reload
            done[gid] = lines
            if i % 500 == 0:
                f.flush()
                print(f"  {season}: {i:,}/{len(todo):,}", flush=True)
    rows = [ln for g in game_ids for ln in done.get(g, [])]
    return pd.DataFrame(rows).drop_duplicates(["game_id", "provider"], keep="first") if rows else pd.DataFrame()


def cmd_backfill(seasons: list[int], lines_too: bool) -> int:
    report = []
    for season in seasons:
        s = sdv("schedule", season)
        g = games_frame(s)
        b = box_frame(sdv("team_box", season))
        db.upsert("ncaab_games", g, "game_id")
        # team rows (all teams seen in the schedule)
        t = pd.concat([pd.DataFrame({"espn_team_id": s[f"{h}_id"].astype(str), "display_name": s[f"{h}_display_name"],
                                     "location": s[f"{h}_location"], "name": s[f"{h}_name"],
                                     "abbreviation": s[f"{h}_abbreviation"],
                                     "conference_id": s[f"{h}_conference_id"].astype("string")}) for h in ("home", "away")])
        db.upsert("ncaab_teams", t.dropna(subset=["display_name"]).drop_duplicates("espn_team_id", keep="last"), "espn_team_id")
        b = b[b["game_id"].isin(set(g["game_id"]))]
        db.upsert("ncaab_team_games", b, "game_id,team_id")
        n_lines = 0
        if lines_too:
            final = g[g["status"] == "STATUS_FINAL"]["game_id"].tolist()
            ln = backfill_lines(season, final)
            if len(ln):
                ln = ln[ln["game_id"].isin(set(g["game_id"]))]
                db.upsert("ncaab_lines_hist", ln, "game_id,provider")
                n_lines = ln["game_id"].nunique()
            report.append(f"{season}: {len(g):,} games ({(g['status'] == 'STATUS_FINAL').sum():,} final), "
                          f"{len(b):,} team box rows, lines for {n_lines:,} games "
                          f"({n_lines / max((g['status'] == 'STATUS_FINAL').sum(), 1) * 100:.0f}%)")
        else:
            report.append(f"{season}: {len(g):,} games, {len(b):,} team box rows")
        print(report[-1], flush=True)
    print("\n".join(report))
    return 0


def cmd_status() -> int:
    for t in ("ncaab_teams", "ncaab_games", "ncaab_team_games", "ncaab_lines_hist", "ncaab_events", "ncaab_lines",
              "ncaab_team_xwalk", "ncaab_runs"):
        print(f"{t}: {db.count(t):,}" if db.exists(t) else f"{t}: missing (run sql/028)")
    if db.exists("ncaab_team_xwalk"):
        print(f"crosswalk unmapped: {db.count('ncaab_team_xwalk', _raw={'espn_team_id': 'is.null'})}")
    if db.exists("ncaab_events"):
        print(f"events without an ESPN game: {db.count('ncaab_events', _raw={'game_id': 'is.null'})}")
    return 0


def parse_seasons(s: str) -> list[int]:
    if "-" in s:
        a, b = s.split("-")
        return list(range(int(a), int(b) + 1))
    return [int(x) for x in s.split(",")]


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("task", choices=["daily", "backfill", "status", "predict"])
    ap.add_argument("--date", type=dt.date.fromisoformat, default=None)
    ap.add_argument("--dry-run", action="store_true")
    ap.add_argument("--days", type=int, default=7)
    ap.add_argument("--seasons", default="2019-2027")
    ap.add_argument("--no-lines", action="store_true", help="backfill: games + box scores only")
    a = ap.parse_args(argv)
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s %(message)s")
    try:
        from dotenv import load_dotenv
        load_dotenv(ROOT / ".env")
    except ImportError:
        pass
    if a.task == "daily":
        return cmd_daily(a.days)
    if a.task == "predict":
        return cmd_predict(a.date or dt.datetime.now(espn.ET).date(), a.dry_run)
    if a.task == "backfill":
        return cmd_backfill(parse_seasons(a.seasons), not a.no_lines)
    return cmd_status()


if __name__ == "__main__":
    sys.exit(main())
