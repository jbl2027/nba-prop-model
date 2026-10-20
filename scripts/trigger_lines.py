"""Local trigger for lines.yml (GitHub's own cron is often hours late or skipped).

    python -m scripts.trigger_lines [--dry-run]

Run by a Windows scheduled task (scripts/install_lines_trigger.ps1). Inside the collection window
(10:00 AM - 10:15 PM ET) it dispatches `lines.yml` on main via the gh CLI; outside it does nothing.
Log: data/trigger_lines.log. GitHub's cron stays on as a backup; duplicate runs only re-store changed lines.
"""
from __future__ import annotations

import argparse
import datetime as dt
import logging
import subprocess
from pathlib import Path
from zoneinfo import ZoneInfo

ET = ZoneInfo("America/New_York")
ROOT = Path(__file__).resolve().parent.parent
LOG = ROOT / "data" / "trigger_lines.log"
WINDOW = (dt.time(10, 0), dt.time(22, 15))
SEASON_MONTHS = {10, 11, 12, 1, 2, 3, 4, 5, 6}


def dispatch(dry_run: bool) -> None:
    cmd = ["gh", "workflow", "run", "lines.yml", "--ref", "main", "-f", "task=collect"]
    if dry_run:
        logging.info("dry run: %s", " ".join(cmd))
        return
    r = subprocess.run(cmd, cwd=ROOT, capture_output=True, text=True, timeout=60)
    if r.returncode:
        logging.error("gh failed (%s): %s", r.returncode, (r.stderr or r.stdout).strip())
    else:
        logging.info("dispatched lines.yml %s", r.stdout.strip())


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--dry-run", action="store_true")
    a = ap.parse_args()
    LOG.parent.mkdir(exist_ok=True)
    logging.basicConfig(filename=LOG, level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")
    now = dt.datetime.now(ET)
    if now.month not in SEASON_MONTHS or not WINDOW[0] <= now.time() <= WINDOW[1]:
        logging.info("outside window (%s ET), nothing to do", now.strftime("%H:%M"))
        return
    dispatch(a.dry_run)


if __name__ == "__main__":
    main()
