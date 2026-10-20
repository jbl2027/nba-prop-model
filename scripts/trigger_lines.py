"""Local trigger for lines.yml (GitHub's own cron is often hours late or skipped).

    python -m scripts.trigger_lines [--dry-run]

Run every 5 min by a Windows scheduled task (scripts/install_lines_trigger.ps1). Inside the collection window
(10:00 AM - 10:15 PM ET) it dispatches `lines.yml` on main via the gh CLI:
  - regular: once per 30-min slot, at :03/:33 (first task run in minutes 3-7 / 33-37 of the half hour);
  - pre-tip: once per tip time, when a game tips in 8-13 min (snapshot ~10 min before tip, its closing line).
Today's tips come from the ESPN scoreboard (free; refreshed at most every 30 min). State (what was dispatched
today) is in data/trigger_lines_state.json, the log in data/trigger_lines.log. GitHub's cron stays on as a backup;
the collector skips a game snapshotted < 10 min ago, so overlapping triggers cost no extra quota.
"""
from __future__ import annotations

import argparse
import datetime as dt
import json
import logging
import subprocess
from pathlib import Path
from zoneinfo import ZoneInfo

ET = ZoneInfo("America/New_York")
ROOT = Path(__file__).resolve().parent.parent
LOG = ROOT / "data" / "trigger_lines.log"
STATE = ROOT / "data" / "trigger_lines_state.json"
WINDOW = (dt.time(10, 0), dt.time(22, 15))
SEASON_MONTHS = {10, 11, 12, 1, 2, 3, 4, 5, 6}
SLOT_MIN = (3, 8)            # regular dispatch in minutes [3, 8) of each half hour
PRETIP_MIN = (8.0, 13.0)     # pre-tip dispatch when the next tip is 8-13 min away
SCHEDULE_EVERY = dt.timedelta(minutes=30)


def dispatch(why: str, dry_run: bool) -> bool:
    cmd = ["gh", "workflow", "run", "lines.yml", "--ref", "main", "-f", "task=collect"]
    if dry_run:
        logging.info("dry run (%s): %s", why, " ".join(cmd))
        return True
    r = subprocess.run(cmd, cwd=ROOT, capture_output=True, text=True, timeout=60)
    if r.returncode:
        logging.error("gh failed (%s, %s): %s", why, r.returncode, (r.stderr or r.stdout).strip())
        return False
    logging.info("dispatched lines.yml (%s) %s", why, r.stdout.strip())
    return True


def load_state(today: str) -> dict:
    try:
        s = json.loads(STATE.read_text())
    except (OSError, ValueError):
        s = {}
    return s if s.get("date") == today else {"date": today, "done": [], "tips": [], "tips_at": None}


def tips_today(state: dict, now: dt.datetime) -> list[dt.datetime]:
    """Today's tip times (UTC) of games not yet tipped; ESPN scoreboard, cached in state for SCHEDULE_EVERY."""
    at = dt.datetime.fromisoformat(state["tips_at"]) if state.get("tips_at") else None
    if at is None or now - at >= SCHEDULE_EVERY:
        try:
            from nbaprops import lines
            games = lines.open_games(now.astimezone(ET).date(), now.astimezone(dt.timezone.utc))
            state["tips"] = sorted({g["tip_utc"].isoformat() for g in games})
            state["tips_at"] = now.isoformat()
        except Exception as e:  # noqa: BLE001 - no schedule: regular slots still fire
            logging.warning("ESPN scoreboard: %s", e)
    return [dt.datetime.fromisoformat(t) for t in state.get("tips", [])]


def due(now: dt.datetime, tips: list[dt.datetime], done: set[str]) -> list[str]:
    """Dispatch reasons due now that have not been dispatched today."""
    out = []
    slot = now.replace(minute=now.minute // 30 * 30, second=0, microsecond=0)
    if SLOT_MIN[0] <= now.minute - slot.minute < SLOT_MIN[1] and f"slot {slot:%H:%M}" not in done:
        out.append(f"slot {slot:%H:%M}")
    for t in tips:
        mtt = (t - now).total_seconds() / 60
        key = f"pretip {t.astimezone(ET):%H:%M}"
        if PRETIP_MIN[0] <= mtt <= PRETIP_MIN[1] and key not in done and key not in out:
            out.append(key)
    return out


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--dry-run", action="store_true")
    a = ap.parse_args()
    LOG.parent.mkdir(exist_ok=True)
    logging.basicConfig(filename=LOG, level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")
    now = dt.datetime.now(ET)
    if now.month not in SEASON_MONTHS or not WINDOW[0] <= now.time() <= WINDOW[1]:
        return
    state = load_state(now.date().isoformat())
    reasons = due(now, tips_today(state, now), set(state["done"]))
    if reasons and dispatch(" + ".join(reasons), a.dry_run) and not a.dry_run:
        state["done"] += reasons
    STATE.write_text(json.dumps(state, indent=1))


if __name__ == "__main__":
    main()
