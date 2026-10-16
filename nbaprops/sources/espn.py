"""ESPN public site/core APIs (scoreboard; historical spreads/totals)."""
from __future__ import annotations

from nbaprops import http

SITE = "https://site.api.espn.com/apis/site/v2/sports/basketball/nba"
CORE = "https://sports.core.api.espn.com/v2/sports/basketball/leagues/nba"


def scoreboard(yyyymmdd: str) -> dict:
    r = http.get(f"{SITE}/scoreboard", params={"dates": yyyymmdd})
    r.raise_for_status()
    return r.json()


def summary(event_id: str) -> dict:
    r = http.get(f"{SITE}/summary", params={"event": event_id})
    r.raise_for_status()
    return r.json()


def core_odds(event_id: str) -> list[dict]:
    r = http.get(f"{CORE}/events/{event_id}/competitions/{event_id}/odds")
    r.raise_for_status()
    return r.json().get("items", [])


def _is_pregame(p: dict) -> bool:
    name = (p.get("provider") or {}).get("name", "")
    return "live" not in name.lower() and p.get("spread") is not None and p.get("overUnder") is not None


def pregame_line(event_id: str) -> dict | None:
    """Best available pregame spread/total for an event, or None.

    Tries summary.pickcenter first, then the core odds list. In-game ("Live") providers are skipped.
    ESPN does not timestamp these; they are most likely closing lines, which land slightly after
    our asof_ts (tip - 60 min). Treat as a known, small point-in-time violation.
    """
    for p in summary(event_id).get("pickcenter") or []:
        if _is_pregame(p):
            return {"source": "espn_pickcenter", "provider": p["provider"].get("name"),
                    "spread": p["spread"], "total": p["overUnder"], "details": p.get("details")}
    for p in core_odds(event_id):
        if _is_pregame(p):
            return {"source": "espn_core", "provider": p["provider"].get("name"),
                    "spread": p["spread"], "total": p["overUnder"], "details": p.get("details")}
    return None
