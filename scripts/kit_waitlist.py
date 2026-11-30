"""Founding-member waitlist -> Kit tag 'founding_waitlist' (user 2026-11-30: launch email with the FOUNDING50 code).
    python -m scripts.kit_waitlist [--dry-run]
- Reads founding_waitlist (sql/045, service role). Everyone already in Kit just gets the tag (an unsubscribed person
  stays unsubscribed: tagging never changes state). Anyone not in Kit yet is added as active (they asked to hear about
  launch) and tagged. Re-runnable: run it again right before the launch email to catch late sign-ups.
- Prints counts only: never prints an email address (PII). Keys from .env (never printed).
Run `python -m scripts.kit_sync` first (before every email)."""
from __future__ import annotations

import argparse
import os
import time

import requests
from dotenv import load_dotenv

from nbaprops import db
from scripts.kit_sync import KIT, TYPO, kit_emails, tag_id, tagged

TAG = "founding_waitlist"


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--dry-run", action="store_true")
    a = ap.parse_args()
    load_dotenv(os.path.join(os.path.dirname(__file__), "..", ".env"))
    K = {"X-Kit-Api-Key": "".join(os.environ["KIT_API_KEY"].split()), "Content-Type": "application/json"}
    w = db.select("founding_waitlist", "email")
    emails = sorted({e.strip().lower() for e in w["email"].dropna()})
    dom = [e.split("@")[-1] for e in emails]
    bad = {e for e, d in zip(emails, dom) if d in TYPO or "." not in d}
    emails = [e for e in emails if e not in bad]
    have = kit_emails(K)
    tid = tag_id(K, TAG, a.dry_run)
    already = tagged(K, tid)
    new = [e for e in emails if e not in have]
    todo = [e for e in emails if e not in already]
    print(f"waitlist {len(emails)} (skipped {len(bad)} invalid); in Kit already {len(emails) - len(new)}; "
          f"to add to Kit {len(new)}; to tag {len(todo)} (already tagged {len(emails) - len(todo)})")
    if a.dry_run:
        return
    added = tagged_n = fail = 0
    for e in new:
        c = requests.post(f"{KIT}/subscribers", headers=K, json={"email_address": e, "state": "active"}, timeout=30)
        if c.status_code >= 300:
            fail += 1
            print("create failed:", c.status_code)
            continue
        added += 1
        time.sleep(0.25)
    for e in todo:
        r = requests.post(f"{KIT}/tags/{tid}/subscribers", headers=K, json={"email_address": e}, timeout=30)
        if r.status_code < 300:
            tagged_n += 1
        else:
            fail += 1
            print("tag failed:", r.status_code)
        time.sleep(0.2)
    print(f"added {added}; tagged {tagged_n}; failed {fail}; tag id {tid}")


if __name__ == "__main__":
    main()
