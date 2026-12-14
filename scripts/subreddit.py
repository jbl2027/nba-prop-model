"""r/PropPredictor bot posts (nbaprops/content/subreddit.py, sql/082, docs/SUBREDDIT_BOT.md).

  python -m scripts.subreddit preview --kind rankings [--date D]   -> data/subreddit/<date>/<kind>.md + PNGs (nothing stored)
  python -m scripts.subreddit build --kind pieces [--date D]       -> queue it in sub_posts (the bot posts it at post_at)
  python -m scripts.subreddit queue [--days 3]                     -> what's queued / posted
"""
from __future__ import annotations

import argparse
import datetime as dt
from pathlib import Path

from dotenv import load_dotenv

load_dotenv(".env")

from nbaprops import db  # noqa: E402
from nbaprops.content import subreddit as sr  # noqa: E402


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("cmd", choices=["preview", "build", "queue"])
    ap.add_argument("--kind", choices=sorted(sr.BUILDERS))
    ap.add_argument("--date")
    ap.add_argument("--days", type=int, default=3)
    a = ap.parse_args(argv)
    day = dt.date.fromisoformat(a.date) if a.date else dt.datetime.now(sr.ET).date()
    if a.cmd == "queue":
        r = db.select("sub_posts", "post_date,kind,status,post_at,attempts,reddit_url,error,title",
                      {"post_date": f"gte.{day - dt.timedelta(days=a.days)}"}, order="post_at")
        print(r.to_string() if len(r) else "nothing queued")
        return 0
    if not a.kind:
        ap.error("--kind is required")
    local = Path("data/subreddit") / str(day) if a.cmd == "preview" else None
    ok = sr.BUILDERS[a.kind](day, local=local)
    return 0 if ok else 1


if __name__ == "__main__":
    raise SystemExit(main())
