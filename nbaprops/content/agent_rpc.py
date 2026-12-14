"""Reply-agent RPC calls without the token ever touching a file or the output (sql/029, docs/CONTENT_REPLIES.md).
Reads SUPABASE_URL, SUPABASE_ANON_KEY and CONTENT_AGENT_TOKEN from the environment (trimmed), prints only the response.
Standard library only (the routine's sandbox has no project dependencies installed).

    python3 -m nbaprops.content.agent_rpc board [out.json]
    python3 -m nbaprops.content.agent_rpc check props.json        # [{"player_key", "market", "side", "line"}, ...]
    python3 -m nbaprops.content.agent_rpc submit replies.json     # [{"platform", "target_url", ..., "comment"}, ...]
    python3 -m nbaprops.content.agent_rpc talk talk.json          # trending-post replies (sql/038), max 3 a day
    python3 -m nbaprops.content.agent_rpc stats [out.json]        # our records (X Studio, sql/034)
    python3 -m nbaprops.content.agent_rpc xsubmit posts.json      # [{"text", "post_at", "media", "style"}, ...] (max 4)
    python3 -m nbaprops.content.agent_rpc history [out.json]      # our X Studio posts, last 60 days (sql/081)
"""
from __future__ import annotations

import datetime as dt
import json
import os
import sys
import urllib.error
import urllib.request
from zoneinfo import ZoneInfo

RPC = {"board": ("content_agent_board", None), "check": ("content_agent_check", "p_props"),
       "submit": ("content_agent_submit_replies", "p_replies"), "stats": ("content_agent_stats", None),
       "xsubmit": ("content_agent_submit_xposts", "p_posts"), "talk": ("content_agent_submit_talk", "p_replies"),
       "history": ("content_agent_studio_history", None)}


def env(name: str) -> str:
    v = "".join((os.environ.get(name) or "").split())
    if not v:
        sys.exit(f"{name} missing")
    return v


def call(task: str, payload: list | None = None, day: str | None = None) -> object:
    fn, arg = RPC[task]
    body = {"p_token": env("CONTENT_AGENT_TOKEN"),
            "p_date": day or dt.datetime.now(ZoneInfo("America/New_York")).date().isoformat()}
    if arg:
        body[arg] = payload or []
    key = env("SUPABASE_ANON_KEY")
    req = urllib.request.Request(f"{env('SUPABASE_URL').rstrip('/')}/rest/v1/rpc/{fn}", data=json.dumps(body).encode(),
                                 headers={"apikey": key, "Authorization": f"Bearer {key}",
                                          "Content-Type": "application/json"})
    try:
        with urllib.request.urlopen(req, timeout=60) as r:
            return json.loads(r.read() or b"null")
    except urllib.error.HTTPError as e:            # PostgREST error body (never contains the token)
        sys.exit(f"HTTP {e.code}: {e.read().decode(errors='replace')[:500]}")


def main(argv: list[str]) -> None:
    if not argv or argv[0] not in RPC:
        sys.exit(__doc__)
    task = argv[0]
    if task in ("board", "stats", "history"):
        out = call(task)
        if len(argv) > 1:
            with open(argv[1], "w", encoding="utf-8") as f:
                json.dump(out, f)
            print(f"{len(out or [])} {'players' if task == 'board' else 'posts' if task == 'history' else 'keys'} -> {argv[1]}")
        else:
            print(json.dumps(out, indent=1))
        return
    with open(argv[1], encoding="utf-8") as f:
        payload = json.load(f)
    print(json.dumps(call(task, payload), indent=1))


if __name__ == "__main__":
    main(sys.argv[1:])
