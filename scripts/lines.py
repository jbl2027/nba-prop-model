"""Prop line collector entry point (.github/workflows/lines.yml; independent of the daily pipeline).

    python -m scripts.lines                          # cron: exits at once outside game-day windows
    python -m scripts.lines --store local            # test run: writes data/lines/*.parquet only
    python -m scripts.lines --prune                  # weekly: archive + delete price-only ticks (main > 90 d, alt > 14 d)

Needs PROPLINE_API_KEY (and SUPABASE_URL / SUPABASE_SERVICE_KEY for --store supabase). The key is
never printed. A Markdown summary goes to $GITHUB_STEP_SUMMARY.
"""
from __future__ import annotations

import argparse
import datetime as dt
import logging
import os
import sys
from pathlib import Path

from nbaprops import db, lines
from nbaprops.pipeline.store import LocalStore, SupabaseStore

ROOT = Path(__file__).resolve().parents[1]
log = logging.getLogger("lines")


def summary_md(r: dict) -> str:
    out = [f"## Prop lines · {r['et_date']} · {r['status']}", "", f"Run `{r['run_id']}`"]
    if r["status"] in ("before_window", "no_games"):
        return "\n".join(out + ["", "_Nothing to collect (before 10 AM ET, no games, or every game has tipped)._"]) + "\n"
    out += ["", f"Requests this run: {r['requests']} · today (UTC quota day): {r['usage_today']} of cap "
            f"{lines.DAILY_CAP} · PropLine reports {r.get('propline_used')} used · rows inserted {r['rows_inserted']}, "
            f"unchanged {r['rows_unchanged']}", "",
            "| game | tip ET | min to tip | closing | HTTP | main lines | inserted |", "|---|---|---|---|---|---|---|"]
    for g in r["games"]:
        out.append(f"| {g['game']} | {g['tip_et']} | {g['minutes_to_tip']} | {'yes' if g['closing'] else ''} | {g['http']} "
                   f"| {g['lines']} | {g['inserted']} |")
    if r.get("unmapped"):
        out += ["", f"Unmapped players (stored with player_key null): {r['unmapped']}"]
    if r.get("detail"):
        out += ["", f"Notes: {r['detail']}"]
    return "\n".join(out) + "\n"


def prune_md(logs: list[dict]) -> str:
    out = ["## Prop lines · weekly prune", ""]
    if not logs:
        return "\n".join(out + ["_No week older than 90 days (main lines) or 14 days (alternate lines) has price-only "
                                "ticks left to prune._"]) + "\n"
    out += ["| week | games | archived | in file | deleted | status | file |", "|---|---|---|---|---|---|---|"]
    for l in logs:
        out.append(f"| {l['week']} | {l['games']} | {l['rows_archived']} | {l['rows_in_file']} | {l['rows_deleted']} "
                   f"| {l['status']} | {l['file_path']} |")
        if l.get("detail"):
            out.append(f"\n{l['week']}: {l['detail']}")
    return "\n".join(out) + "\n"


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--store", default="supabase", choices=["supabase", "local"])
    ap.add_argument("--local-dir", default=str(ROOT / "data" / "lines"))
    ap.add_argument("--date", help="ET slate date (default today)")
    ap.add_argument("--cap", type=int, default=lines.DAILY_CAP)
    ap.add_argument("--prune", action="store_true", help="weekly archive + prune instead of collecting")
    args = ap.parse_args()
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s %(message)s")
    try:                                   # local runs: keys from .env (Actions: secrets in the environment)
        from dotenv import load_dotenv
        load_dotenv(ROOT / ".env")
    except ImportError:
        pass
    if args.store == "supabase" and not db.exists("prop_lines"):   # exit 0: no red run every 30 min
        print("::warning::Supabase prop tables missing: apply sql/004_prop_lines.sql in the SQL editor")
        return
    store = SupabaseStore() if args.store == "supabase" else LocalStore(Path(args.local_dir))
    if args.prune:
        bucket = lines.SupabaseBucket() if args.store == "supabase" else lines.LocalBucket(Path(args.local_dir))
        logs = lines.prune(store, bucket) + lines.prune_alt(store, bucket)
        md = prune_md(logs)
        if os.environ.get("GITHUB_STEP_SUMMARY"):
            with open(os.environ["GITHUB_STEP_SUMMARY"], "a", encoding="utf-8") as f:
                f.write(md)
        print(md)
        if any(l["status"] != "ok" for l in logs):
            sys.exit(1)
        return
    r = lines.run(store, et_date=dt.date.fromisoformat(args.date) if args.date else None, cap=args.cap)
    md = summary_md(r)
    if args.store == "supabase" and r["status"] not in ("before_window", "no_games"):
        md += f"\n{lines.refresh_dashboard(dt.date.fromisoformat(r['et_date']))}\n"
        from nbaprops import alerts              # intraday edge alerts to ntfy (sql/072); never fails the run
        md += f"\n{alerts.run(dt.date.fromisoformat(r['et_date']), live=r.get("live"), fetched=r.get("fetched_games"))}\n"
        from nbaprops import novig               # Novig exchange collection + guarded bot (sql/085); never fails the run
        md += f"\n{novig.run(et_date=dt.date.fromisoformat(r['et_date']))}\n"
    if args.store == "supabase":                 # NCAAM daily data job (sql/028), once per ET day; never fails the run
        try:
            from scripts import ncaab
            if ncaab.daily_due():
                ncaab.cmd_daily(7)
                md += "\nNCAAM daily data job: ok\n"
        except Exception as e:                   # noqa: BLE001
            md += f"\nNCAAM daily data job failed ({type(e).__name__}); retried on the next run\n"
    if os.environ.get("GITHUB_STEP_SUMMARY"):
        with open(os.environ["GITHUB_STEP_SUMMARY"], "a", encoding="utf-8") as f:
            f.write(md)
    print(md)
    if r["status"] == "failed":
        sys.exit(1)


if __name__ == "__main__":
    main()
