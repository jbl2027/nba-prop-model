"""Sync site accounts (Supabase auth users) into Kit before every email (user 2026-11-19: "do this before every email").
    python -m scripts.kit_sync [--dry-run]
- Adds every account Kit doesn't have yet (any state), first name from profiles.display_name. People already in Kit
  are never touched, so an unsubscribed person is never resubscribed.
- Tags: confirmed accounts -> 'site_user'; unconfirmed -> 'unconfirmed' (the /auth resend flow uses that tag).
  An account that confirmed since the last sync gets 'site_user' and loses 'unconfirmed'.
- Skips obvious typo / invalid domains. Prints counts only: never prints an email address (PII).
Keys: KIT_API_KEY and the Supabase service key from .env (never printed)."""
from __future__ import annotations

import argparse
import os
import time

import pandas as pd
import requests
from dotenv import load_dotenv

from nbaprops import db

KIT = "https://api.kit.com/v4"
TYPO = {"gmail.cm", "gmial.com", "gmai.com", "yaho.com", "gmail.co", "hotmal.com"}


def auth_users() -> pd.DataFrame:
    url, h = db._cfg()
    rows, page = [], 1
    while True:
        r = requests.get(f"{url}/auth/v1/admin/users", headers=h, params={"per_page": 1000, "page": page}, timeout=60)
        r.raise_for_status()
        us = r.json().get("users", [])
        rows += us
        if len(us) < 1000:
            break
        page += 1
    return pd.DataFrame(rows)


def kit_emails(K: dict) -> set[str]:
    out, after = set(), None
    while True:
        params = {"per_page": 1000, "status": "all"}
        if after:
            params["after"] = after
        r = requests.get(f"{KIT}/subscribers", headers=K, params=params, timeout=60)
        r.raise_for_status()
        j = r.json()
        out |= {s["email_address"].strip().lower() for s in j.get("subscribers", [])}
        pg = j.get("pagination") or {}
        if not pg.get("has_next_page"):
            return out
        after = pg.get("end_cursor")


def tag_id(K: dict, name: str, dry: bool) -> int | None:
    tags = {t["name"]: t["id"] for t in requests.get(f"{KIT}/tags", headers=K, params={"per_page": 1000}, timeout=30).json()["tags"]}
    if name in tags or dry:
        return tags.get(name)
    return requests.post(f"{KIT}/tags", headers=K, json={"name": name}, timeout=30).json()["tag"]["id"]


def tagged(K: dict, tid: int | None) -> set[str]:
    if tid is None:
        return set()
    out, after = set(), None
    while True:
        params = {"per_page": 1000}
        if after:
            params["after"] = after
        j = requests.get(f"{KIT}/tags/{tid}/subscribers", headers=K, params=params, timeout=60).json()
        out |= {s["email_address"].strip().lower() for s in j.get("subscribers", [])}
        pg = j.get("pagination") or {}
        if not pg.get("has_next_page"):
            return out
        after = pg.get("end_cursor")


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--dry-run", action="store_true")
    a = ap.parse_args()
    load_dotenv(os.path.join(os.path.dirname(__file__), "..", ".env"))
    K = {"X-Kit-Api-Key": "".join(os.environ["KIT_API_KEY"].split()), "Content-Type": "application/json"}
    u = auth_users()
    u = u[u.email.notna()].copy()
    u["email_l"] = u.email.str.strip().str.lower()
    dom = u.email_l.str.split("@").str[-1]
    bad = ~dom.str.contains(r"\.[a-z]{2,}$", regex=True) | dom.isin(TYPO)
    demo = os.environ.get("VIDEO_DEMO_EMAIL", "").strip().lower()   # launch-video demo member: never emailed
    if demo:
        bad |= u.email_l == demo
    p = db.select("profiles", "user_id,display_name")
    u = u[~bad].merge(p, left_on="id", right_on="user_id", how="left")
    u["confirmed"] = u.email_confirmed_at.notna()
    have = kit_emails(K)
    t_site, t_unc = tag_id(K, "site_user", a.dry_run), tag_id(K, "unconfirmed", a.dry_run)
    in_site, in_unc = tagged(K, t_site), tagged(K, t_unc)
    new = u[~u.email_l.isin(have)]
    print(f"site accounts {len(u)} (skipped {int(bad.sum())} invalid / typo domains); in Kit already {int(u.email_l.isin(have).sum())}; "
          f"to add {len(new)} ({int(new.confirmed.sum())} confirmed, {int((~new.confirmed).sum())} unconfirmed)")
    if a.dry_run:
        return
    added = fail = 0
    for r in new.itertuples():
        body = {"email_address": r.email, "state": "active"}
        if isinstance(r.display_name, str) and r.display_name.strip():
            body["first_name"] = r.display_name.strip()[:40]
        c = requests.post(f"{KIT}/subscribers", headers=K, json=body, timeout=30)
        if c.status_code >= 300:
            fail += 1
            print("create failed:", c.status_code)
            continue
        added += 1
        time.sleep(0.25)
    # tags (only for people now in Kit; never touches unsubscribed state)
    now_in = have | set(new.email_l)
    n_site = n_unc = n_moved = 0
    for r in u[u.email_l.isin(now_in)].itertuples():
        if r.confirmed and r.email_l not in in_site:
            n_site += requests.post(f"{KIT}/tags/{t_site}/subscribers", headers=K, json={"email_address": r.email}, timeout=30).status_code < 300
            time.sleep(0.2)
        if r.confirmed and r.email_l in in_unc:
            sid = requests.get(f"{KIT}/subscribers", headers=K, params={"email_address": r.email, "status": "all"}, timeout=30).json()
            for s in sid.get("subscribers", []):
                n_moved += requests.delete(f"{KIT}/tags/{t_unc}/subscribers/{s['id']}", headers=K, timeout=30).status_code < 300
        if not r.confirmed and r.email_l not in in_unc:
            n_unc += requests.post(f"{KIT}/tags/{t_unc}/subscribers", headers=K, json={"email_address": r.email}, timeout=30).status_code < 300
            time.sleep(0.2)
    print(f"added {added} (failed {fail}); tagged site_user {n_site}, unconfirmed {n_unc}; removed 'unconfirmed' from {n_moved} now confirmed")


if __name__ == "__main__":
    main()
