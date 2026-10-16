"""Milestone 0 smoke test: can each daily data source be reached and parsed from this machine?

Run from GitHub Actions (the real target) or locally for comparison:
    python -m scripts.smoke_test [--out smoke_results.json]

Prints a pass/fail table; when $GITHUB_STEP_SUMMARY is set, also writes it there as markdown.
Statuses: PASS, FAIL, WARN (reachable but empty/partial), EXPECTED_FAIL (stats.nba.com from cloud),
UNEXPECTED_PASS (stats.nba.com worked).
"""
from __future__ import annotations

import argparse
import collections
import datetime as dt
import json
import os
import platform
import sys
import time
import traceback
from zoneinfo import ZoneInfo

from nbaprops import http
from nbaprops.sources import cdn_nba, espn
from nbaprops.sources import injury_report as ir

ET = ZoneInfo("America/New_York")
RESULTS: list[dict] = []

# Historical sample dates for the spreads/totals and injury-PDF checks (all regular-season game days).
SEASON_SAMPLE_DATES = {
    "2021-22": ["20211101", "20220115", "20220310"],
    "2022-23": ["20221115", "20230115", "20230310"],
    "2023-24": ["20231115", "20240115", "20240310"],
    "2024-25": ["20241115", "20250115", "20250310"],
    "2025-26": ["20251115", "20260115", "20260310"],
}
INJURY_HIST_SLOTS = [  # (ET slot, label)
    (dt.datetime(2022, 1, 15, 17, 0), "2021-22 hourly"),
    (dt.datetime(2023, 3, 10, 17, 0), "2022-23 hourly"),
    (dt.datetime(2024, 12, 25, 11, 0), "2024-25 hourly"),
    (dt.datetime(2026, 3, 10, 17, 0), "2025-26 15-min (post 2025-12-22 format)"),
]


def check(name: str, expect_fail: bool = False):
    def deco(fn):
        def run():
            t0 = time.monotonic()
            try:
                status, detail = fn()
            except Exception as e:  # noqa: BLE001 - a smoke test reports every failure
                status, detail = "FAIL", f"{type(e).__name__}: {str(e)[:200]}"
                if os.environ.get("SMOKE_DEBUG"):
                    traceback.print_exc()
            if expect_fail:
                status = {"FAIL": "EXPECTED_FAIL", "PASS": "UNEXPECTED_PASS"}.get(status, status)
            RESULTS.append({"check": name, "status": status, "detail": detail,
                            "secs": round(time.monotonic() - t0, 1)})
            print(f"[{status:>15}] {name}: {detail}", flush=True)
        return run
    return deco


# ---------- cdn.nba.com ----------
_sched_cache: dict = {}


@check("cdn.nba.com scoreboard (today)")
def t_scoreboard():
    sb = cdn_nba.scoreboard()
    return "PASS", f"gameDate={sb['gameDate']} games={len(sb['games'])}"


@check("cdn.nba.com schedule (scheduleLeagueV2_1)")
def t_schedule():
    sched = cdn_nba.schedule()
    _sched_cache["s"] = sched
    n = sum(len(d["games"]) for d in sched["gameDates"])
    done = len(cdn_nba.completed_games(sched))
    return "PASS", f"season={sched['seasonYear']} games={n} final={done}"


@check("cdn.nba.com boxscore (most recent final game)")
def t_boxscore():
    sched = _sched_cache.get("s") or cdn_nba.schedule()
    done = cdn_nba.completed_games(sched)
    if not done:
        return "WARN", "no final games in current schedule yet"
    g = done[-1]
    box = cdn_nba.boxscore(g["gameId"])
    players = [p for t in ("homeTeam", "awayTeam") for p in box[t]["players"]]
    played = [p for p in players if p.get("played") == "1"]
    pts = sum(p["statistics"]["points"] for p in played)
    ok = pts == box["homeTeam"]["score"] + box["awayTeam"]["score"]
    return ("PASS" if ok else "WARN"), (
        f"game={g['gameId']} {box['awayTeam']['teamTricode']}@{box['homeTeam']['teamTricode']} "
        f"players={len(players)} played={len(played)} player-pts-sum==team-score:{ok}")


@check("cdn.nba.com boxscore (historical 2021-22 game 0022100001)")
def t_boxscore_hist():
    box = cdn_nba.boxscore("0022100001")
    return "PASS", f"{box['awayTeam']['teamTricode']}@{box['homeTeam']['teamTricode']} " \
                   f"{box['awayTeam']['score']}-{box['homeTeam']['score']}"


@check("cdn.nba.com odds (today)")
def t_odds():
    j = cdn_nba.odds_today()
    games = j.get("games", [])
    with_spread = 0
    for g in games:
        for m in g.get("markets", []):
            if m.get("name") == "spread" and m.get("books"):
                with_spread += 1
                break
    status = "PASS" if games else "WARN"
    return status, f"games={len(games)} with_spread={with_spread}" + ("" if games else " (no games today)")


# ---------- Injury report ----------
@check("injury report: latest live PDF fetch + parse")
def t_injury_live():
    now = dt.datetime.now(ET).replace(tzinfo=None)
    step = ir.slot_minutes(now.date())
    slot = now.replace(minute=(now.minute // step) * step, second=0, microsecond=0)
    tried = 0
    while tried < (48 * 60) // step:  # look back up to 48h
        pdf = ir.fetch_pdf(ir.report_url(slot))
        if pdf:
            rows = ir.parse_pdf(pdf)
            c = collections.Counter(r.status for r in rows)
            return ("PASS" if rows else "WARN"), (
                f"{ir.report_url(slot).rsplit('/', 1)[1]} report_ts={rows[0].report_ts if rows else '?'} "
                f"rows={len(rows)} {dict(c)}")
        slot -= dt.timedelta(minutes=step)
        step = ir.slot_minutes(slot.date())
        tried += 1
    return "WARN", f"no report published in the last 48h ({tried} slots tried; normal in preseason)"


@check("injury report: official.nba.com index page")
def t_injury_index():
    r = http.get("https://official.nba.com/nba-injury-report-2025-26-season/")
    return ("PASS" if r.ok else "FAIL"), f"HTTP {r.status_code}"


def _injury_hist(slot: dt.datetime, label: str):
    @check(f"(b) injury PDF URL pattern: {label} {slot:%Y-%m-%d %I:%M%p}")
    def t():
        url = ir.report_url(slot)
        pdf = ir.fetch_pdf(url)
        if not pdf:
            return "FAIL", f"not found: {url}"
        rows = ir.parse_pdf(pdf)
        players = [r for r in rows if r.player]
        c = collections.Counter(r.status for r in rows)
        bad = sum(1 for r in players if not (r.team and r.matchup and r.game_date and r.reason))
        status = "PASS" if players and bad == 0 else "WARN"
        return status, (f"{url.rsplit('/', 1)[1]} report_ts={rows[0].report_ts} rows={len(rows)} "
                        f"incomplete={bad} {dict(c)}")
    return t


# ---------- ESPN ----------
@check("ESPN scoreboard (today)")
def t_espn():
    today = dt.datetime.now(ET).strftime("%Y%m%d")
    j = espn.scoreboard(today)
    return "PASS", f"date={today} events={len(j.get('events', []))}"


# ---------- stats.nba.com (expected to be blocked from cloud IPs) ----------
@check("stats.nba.com via nba_api (expected blocked on cloud)", expect_fail=True)
def t_stats():
    from nba_api.stats.endpoints import leaguegamelog
    df = leaguegamelog.LeagueGameLog(season="2024-25", timeout=25).get_data_frames()[0]
    return "PASS", f"rows={len(df)}"


# ---------- (a) historical spreads/totals ----------
def _hist_spreads(season: str, dates: list[str]):
    @check(f"(a) historical spread/total coverage via ESPN: {season}")
    def t():
        n = hit = 0
        providers = collections.Counter()
        for d in dates:
            for ev in espn.scoreboard(d).get("events", [])[:4]:
                n += 1
                line = espn.pregame_line(ev["id"])
                if line:
                    hit += 1
                    providers[f"{line['source']}:{line['provider']}"] += 1
        pct = 100 * hit / n if n else 0
        status = "PASS" if pct >= 90 else ("WARN" if pct > 0 else "FAIL")
        return status, f"{hit}/{n} sampled games have pregame spread+total ({pct:.0f}%) {dict(providers)}"
    return t


@check("(a) historical odds via cdn.nba.com (odds_<gameId>.json, 2021-22)")
def t_cdn_hist_odds():
    r = http.get(f"{cdn_nba.BASE}/liveData/odds/odds_0022100001.json")
    if r.ok:
        return "PASS", f"HTTP 200, {len(r.content)} bytes"
    return "FAIL", f"HTTP {r.status_code} (no per-game historical odds file on cdn.nba.com)"


@check("(a) sportsdataverse GitHub releases: any NBA betting/odds asset?")
def t_sdv():
    hits = []
    nba_tags = []
    for repo in ("sportsdataverse/sportsdataverse-data", "sportsdataverse/hoopR-nba-data"):
        r = http.get(f"https://api.github.com/repos/{repo}/releases", params={"per_page": 100})
        if not r.ok:
            continue
        for rel in r.json():
            tag = rel.get("tag_name", "")
            if "nba" in tag.lower():
                nba_tags.append(tag)
                if any(k in tag.lower() for k in ("odds", "betting", "line", "spread")):
                    hits.append(f"{repo}:{tag}")
    if hits:
        return "PASS", f"found: {hits}"
    return "FAIL", f"no NBA odds/betting release; NBA tags seen: {sorted(set(nba_tags))[:12]}"


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--out", default="smoke_results.json")
    args = ap.parse_args()

    print(f"Smoke test @ {dt.datetime.now(dt.timezone.utc).isoformat(timespec='seconds')} "
          f"host={platform.node()} runner={'github-actions' if os.environ.get('GITHUB_ACTIONS') else 'local'}")
    checks = [t_scoreboard, t_schedule, t_boxscore, t_boxscore_hist, t_odds,
              t_injury_live, t_injury_index,
              *[_injury_hist(s, lbl) for s, lbl in INJURY_HIST_SLOTS],
              t_espn, t_stats,
              *[_hist_spreads(s, d) for s, d in SEASON_SAMPLE_DATES.items()],
              t_cdn_hist_odds, t_sdv]
    for c in checks:
        c()

    width = max(len(r["check"]) for r in RESULTS)
    lines = [f"{'CHECK'.ljust(width)} | {'STATUS':<15} | DETAIL", "-" * (width + 40)]
    lines += [f"{r['check'].ljust(width)} | {r['status']:<15} | {r['detail']}" for r in RESULTS]
    print("\n" + "\n".join(lines))

    md = ["| Check | Status | Detail |", "|---|---|---|"]
    md += [f"| {r['check']} | **{r['status']}** | {r['detail'].replace('|', '/')} |" for r in RESULTS]
    if os.environ.get("GITHUB_STEP_SUMMARY"):
        with open(os.environ["GITHUB_STEP_SUMMARY"], "a", encoding="utf-8") as f:
            f.write("## Milestone 0 smoke test\n\n" + "\n".join(md) + "\n")
    with open(args.out, "w", encoding="utf-8") as f:
        json.dump({"ran_at_utc": dt.datetime.now(dt.timezone.utc).isoformat(),
                   "runner": "github-actions" if os.environ.get("GITHUB_ACTIONS") else "local",
                   "results": RESULTS}, f, indent=2)

    # Exit non-zero only on hard failures of the sources the daily pipeline depends on.
    critical = [r for r in RESULTS if r["status"] == "FAIL" and not r["check"].startswith("(a)")]
    return 1 if critical else 0


if __name__ == "__main__":
    sys.exit(main())
