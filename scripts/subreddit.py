"""r/PropPredictor bot posts (nbaprops/content/subreddit.py, sql/082, docs/SUBREDDIT_BOT.md).

  python -m scripts.subreddit preview --kind rankings [--date D]   -> data/subreddit/<date>/<kind>.md + PNGs (nothing stored)
  python -m scripts.subreddit build --kind pieces [--date D]       -> queue it in sub_posts (the bot posts it at post_at)
  python -m scripts.subreddit queue [--days 3]                     -> what's queued / posted
"""
from __future__ import annotations

import argparse
import json
import datetime as dt
from pathlib import Path

import pandas as pd

from dotenv import load_dotenv

load_dotenv(".env")

from nbaprops import db  # noqa: E402
from nbaprops.content import subreddit as sr  # noqa: E402


BUNDLE = Path("reddit-bot/src/queue.json")


def bundle(now: dt.datetime | None = None) -> int:
    """Write the posts due from 6 h ago to 24 h ahead into the Devvit app's src/queue.json, graphics as data URLs
    (content.yml then uploads + installs the app; the app posts each once, Redis dedupes). Prints the count last, for
    the workflow. Rows stay 'queued': the app can't report back (no fetch), its log has the links."""
    now = now or dt.datetime.now(dt.timezone.utc)
    rows = db.select("sub_posts", "*", {"status": "eq.queued", "and": f"(post_at.gte.{(now - dt.timedelta(hours=6)).isoformat()},"
                                                                     f"post_at.lte.{(now + dt.timedelta(hours=24)).isoformat()})"},
                     order="post_at")
    out = []
    for r in rows.to_dict("records") if len(rows) else []:
        blocks = r["blocks"]
        imgs = r.get("images") if isinstance(r.get("images"), dict) else None
        out.append({"id": int(r["id"]), "kind": r["kind"], "title": r["title"],
                    "flair": r["flair"] if isinstance(r.get("flair"), str) else None, "blocks": blocks,
                    "sticky": bool(r["sticky"]), "images": imgs or sr.data_urls(blocks),
                    "post_at": pd.Timestamp(r["post_at"]).tz_convert("UTC").strftime("%Y-%m-%dT%H:%M:%SZ")})
        print(f"bundled {r['kind']} {r['post_date']} for {pd.Timestamp(r['post_at']).tz_convert(sr.ET):%a %H:%M} ET")
    BUNDLE.write_text(json.dumps(out, ensure_ascii=False), encoding="utf-8")
    return len(out)


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("cmd", choices=["preview", "build", "queue", "bundle"])
    ap.add_argument("--kind", choices=sorted(sr.BUILDERS))
    ap.add_argument("--date")
    ap.add_argument("--days", type=int, default=3)
    a = ap.parse_args(argv)
    day = dt.date.fromisoformat(a.date) if a.date else dt.datetime.now(sr.ET).date()
    if a.cmd == "bundle":
        print(bundle())
        return 0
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
