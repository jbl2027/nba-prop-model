"""Milestone 4: official injury report backfill, 2021-22 through 2025-26 (local; resumable).

    python -m scripts.injury_backfill --stage download [--seasons S,...]   # PDFs -> data/raw/injury_pdfs/
    python -m scripts.injury_backfill --stage parse                        # -> data/processed/<S>/injury_reports.parquet
    python -m scripts.injury_backfill --stage asof                         # -> data/processed/<S>/injury_asof.parquet

Only the slots needed (CLAUDE.md): for every game, the last report whose PDF timestamp is <= asof_ts
(tip - 60 min). Start from the slot at/before asof and step back one slot at a time (hourly through
2025-12-21, 15-min after) until a PDF stamped <= asof is found, at most MAX_BACK slots. Raw PDFs are kept
immutable (never re-downloaded); a slot that returned 403 (= no such report) is remembered in
missing.txt and not requested again; other failures are retried on the next run.

asof stage, per game and team: the rows of that report for the game's date and matchup, players matched
to NBA ids by name within the team's season roster (everyone ESPN/nba_api listed for the team that season),
then season-wide unique name, then a unique name over all players/seasons (whole-season absences);
unmatched rows are kept with nba_player_id null and counted.
"""
from __future__ import annotations

import argparse
import datetime as dt
import logging
from concurrent.futures import ProcessPoolExecutor
from pathlib import Path
from zoneinfo import ZoneInfo

import pandas as pd

from nbaprops import http
from nbaprops.crosswalk import norm_name
from nbaprops.reference.teams import TEAMS
from nbaprops.sources import injury_report as ir

log = logging.getLogger("injury_backfill")
ROOT = Path(__file__).resolve().parents[1]
RAW = ROOT / "data" / "raw" / "injury_pdfs"
OUT = ROOT / "data" / "processed"
ET = ZoneInfo("America/New_York")
SEASONS = ["2021-22", "2022-23", "2023-24", "2024-25", "2025-26"]
TYPES = ("regular", "playin", "playoffs")
ASOF = pd.Timedelta(minutes=60)
MAX_BACK = 12                    # slots to step back (12 h hourly / 3 h quarter-hourly)
FULLNAME_TO_TRI = {v[3]: k for k, v in TEAMS.items()}


def pdf_path(slot: dt.datetime) -> Path:
    return RAW / slot.strftime("%Y-%m-%d") / f"{slot:%H%M}.pdf"


def load_missing() -> set[str]:
    p = RAW / "missing.txt"
    return set(p.read_text().split()) if p.exists() else set()


def season_games(season: str) -> pd.DataFrame:
    g = pd.read_parquet(OUT / season / "games.parquet")
    g = g[g["season_type"].isin(TYPES)].copy()
    g["tip_et"] = pd.to_datetime(g["tip_utc"], utc=True).dt.tz_convert(ET)
    g["asof_et"] = (g["tip_et"] - ASOF).dt.tz_localize(None)
    return g


def first_slot(asof: dt.datetime) -> dt.datetime:
    step = ir.slot_minutes(asof.date())
    t = asof.replace(second=0, microsecond=0)
    return t - dt.timedelta(minutes=t.minute % step)


def header_ts(pdf: bytes) -> str | None:
    """Report time (ET, ISO) from the page-1 header; parsing the whole PDF is ~10x slower."""
    import io
    import pdfplumber
    with pdfplumber.open(io.BytesIO(pdf)) as doc:
        m = ir._HDR_RE.search(doc.pages[0].extract_text() or "")
    if not m:
        return None
    return dt.datetime.strptime(f"{m.group(1)} {m.group(2)} {m.group(3)}", "%m/%d/%y %I:%M %p").isoformat()


# ------------------------------------------------------------------ download
RUN_TIMES = {"morning": dt.time(10, 0), "pretip": dt.time(17, 30)}   # live runs (scripts/daily.py)


def runtime_asofs(seasons: list[str]) -> list[dt.datetime]:
    """10:00 and 17:30 ET on every game date: the reports a live morning / pre-tip run would have seen."""
    days = sorted({d for s in seasons for d in season_games(s)["tip_et"].dt.date})
    return [dt.datetime.combine(d, t) for d in days for t in RUN_TIMES.values()]


def download(seasons: list[str], asofs: list[dt.datetime] | None = None) -> None:
    RAW.mkdir(parents=True, exist_ok=True)
    missing = load_missing()
    ts_cache: dict[Path, str | None] = {}
    asofs = asofs or sorted({a.to_pydatetime() for s in seasons for a in season_games(s)["asof_et"]})
    log.info("%d distinct as-of times", len(asofs))
    stats = {"have": 0, "fetched": 0, "missing": 0, "failed": 0, "none_found": 0}
    for n, asof in enumerate(asofs):
        slot = first_slot(asof)
        found = False
        for _ in range(MAX_BACK):
            url, p = ir.report_url(slot), pdf_path(slot)
            if url not in missing:
                if not p.exists():
                    try:
                        r = http.get(url, timeout=30)
                    except Exception as e:  # noqa: BLE001 - retried next run
                        log.warning("fetch %s: %s", url, type(e).__name__)
                        stats["failed"] += 1
                        break
                    if r.status_code == 200 and r.content[:4] == b"%PDF":
                        p.parent.mkdir(parents=True, exist_ok=True)
                        p.write_bytes(r.content)
                        stats["fetched"] += 1
                    elif r.status_code in (403, 404):
                        missing.add(url)
                        with open(RAW / "missing.txt", "a") as f:
                            f.write(url + "\n")
                        stats["missing"] += 1
                    else:
                        log.warning("fetch %s: HTTP %s", url, r.status_code)
                        stats["failed"] += 1
                        break
                else:
                    stats["have"] += 1
                if p.exists():
                    if p not in ts_cache:
                        try:
                            ts_cache[p] = header_ts(p.read_bytes())
                        except Exception:  # noqa: BLE001 - unparseable: treat as unusable
                            ts_cache[p] = None
                    ts = ts_cache[p]
                    if ts and dt.datetime.fromisoformat(ts) <= asof:
                        found = True
                        break
            slot -= dt.timedelta(minutes=ir.slot_minutes(slot.date()))
        stats["none_found"] += not found
        if n % 200 == 0:
            log.info("%d/%d as-of times  %s", n, len(asofs), stats)
    log.info("done %s", stats)


# ------------------------------------------------------------------ parse
def _parse_one(p: Path) -> list[dict]:
    try:
        rows = ir.rows_as_dicts(ir.parse_pdf(p.read_bytes()))
    except Exception as e:  # noqa: BLE001
        return [{"error": f"{type(e).__name__}: {e}", "pdf": str(p.relative_to(RAW))}]
    return [{**r, "pdf": str(p.relative_to(RAW))} for r in rows]


def parse(workers: int = 8) -> None:
    """Parse PDFs not yet in any season's injury_reports.parquet (incremental) and append."""
    old = [pd.read_parquet(p) for p in OUT.glob("*/injury_reports.parquet")]
    done = set(pd.concat(old)["pdf"]) if old else set()
    pdfs = [p for p in sorted(RAW.glob("*/*.pdf")) if str(p.relative_to(RAW)) not in done]
    log.info("parsing %d new PDFs (%d already parsed)", len(pdfs), len(done))
    if not pdfs:
        return
    with ProcessPoolExecutor(max_workers=workers) as pool:
        rows = [r for chunk in pool.map(_parse_one, pdfs, chunksize=8) for r in chunk]
    df = pd.DataFrame(rows)
    errs = df[df.get("error").notna()] if "error" in df else df.iloc[:0]
    df = df[df["error"].isna()].drop(columns="error") if "error" in df else df
    df["team"] = df["team"].map(lambda t: FULLNAME_TO_TRI.get(t, t))
    df["season"] = pd.to_datetime(df["game_date"]).map(lambda d: f"{d.year if d.month >= 8 else d.year - 1}-"
                                                       f"{(d.year + 1 if d.month >= 8 else d.year) % 100:02d}"
                                                       if pd.notna(d) else None)
    for s, d in df.groupby("season"):
        (OUT / s).mkdir(parents=True, exist_ok=True)
        p = OUT / s / "injury_reports.parquet"
        d = d.drop(columns="season")
        d = pd.concat([pd.read_parquet(p), d], ignore_index=True) if p.exists() else d
        d.to_parquet(p, index=False)
        log.info("%s: %d rows from %d reports", s, len(d), d["pdf"].nunique())
    log.info("parse errors: %d PDFs", len(errs))


# ------------------------------------------------------------------ as-of per game
def _flip(name: str) -> str:
    last, _, first = (name or "").partition(",")
    return norm_name(f"{first.strip()} {last.strip()}")


def all_names() -> dict[str, int]:
    """Normalized name -> NBA id over the players table and every season's listings, if unique
    (players out for a whole season never appear in that season's box scores)."""
    frames = [pd.read_parquet(OUT / "players.parquet")[["nba_player_id", "player_name"]]]
    frames += [pd.read_parquet(OUT / s / "player_games.parquet")[["nba_player_id", "player_name"]] for s in SEASONS]
    a = pd.concat(frames).dropna().drop_duplicates()
    a["key"] = a["player_name"].map(norm_name)
    ids = a.drop_duplicates(["key", "nba_player_id"]).groupby("key")["nba_player_id"].agg(list)
    return {k: int(v[0]) for k, v in ids.items() if len(v) == 1}


def asof(seasons: list[str]) -> None:
    league = all_names()
    for s in seasons:
        g = season_games(s)
        rep = pd.read_parquet(OUT / s / "injury_reports.parquet")
        rep["report_ts"] = pd.to_datetime(rep["report_ts"])
        pg = pd.read_parquet(OUT / s / "player_games.parquet")[["team", "nba_player_id", "player_name"]].dropna(subset=["nba_player_id"])
        pg["key"] = pg["player_name"].map(norm_name)
        team_roster = pg.drop_duplicates(["team", "nba_player_id"])
        by_team = {(t, k): int(n) for t, k, n in zip(team_roster["team"], team_roster["key"], team_roster["nba_player_id"])}
        uniq = team_roster.drop_duplicates("nba_player_id").groupby("key")["nba_player_id"].agg(list)
        season_wide = {k: int(v[0]) for k, v in uniq.items() if len(v) == 1}
        reports = rep[["pdf", "report_ts"]].drop_duplicates().sort_values("report_ts")
        out, cover = [], []
        for x in g.itertuples(index=False):
            usable = reports[reports["report_ts"] <= x.asof_et]
            if not len(usable):
                cover.append({"game_id": x.game_id, "report_ts": None, "minutes_before_tip": None, "rows": 0})
                continue
            last = usable.iloc[-1]
            day = x.tip_et.date().isoformat()
            r = rep[(rep["pdf"] == last["pdf"]) & (rep["game_date"] == day) & rep["team"].isin([x.home, x.away])]
            cover.append({"game_id": x.game_id, "report_ts": last["report_ts"], "rows": len(r),
                          "minutes_before_tip": (x.tip_et.tz_localize(None) - last["report_ts"]).total_seconds() / 60,
                          "not_submitted": int((r["status"] == "NOT_YET_SUBMITTED").sum())})
            for y in r.itertuples(index=False):
                key = _flip(y.player)
                nba = (by_team.get((y.team, key)) or season_wide.get(key) or league.get(key)) if y.player else None
                out.append({"game_id": x.game_id, "team": y.team, "player": y.player, "nba_player_id": nba,
                            "status": y.status, "reason": y.reason, "report_ts": last["report_ts"], "pdf": last["pdf"]})
        o, c = pd.DataFrame(out), pd.DataFrame(cover)
        o["nba_player_id"] = o["nba_player_id"].astype("Int64")
        o.to_parquet(OUT / s / "injury_asof.parquet", index=False)
        c.to_parquet(OUT / s / "injury_coverage.parquet", index=False)
        players = o[o["player"].notna()]
        log.info("%s: games %d, with a report %d, median %.0f min before tip, player rows %d, unmatched %d",
                 s, len(c), int(c["report_ts"].notna().sum()), c["minutes_before_tip"].median(), len(players),
                 int(players["nba_player_id"].isna().sum()))


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--stage", required=True, choices=["download", "download_runtimes", "parse", "asof"])
    ap.add_argument("--seasons", default=",".join(SEASONS))
    args = ap.parse_args()
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")
    seasons = args.seasons.split(",")
    {"download": download, "download_runtimes": lambda s: download(s, runtime_asofs(s)),
     "parse": lambda s: parse(), "asof": asof}[args.stage](seasons)


if __name__ == "__main__":
    main()
