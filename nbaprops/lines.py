"""Prop line collection from the PropLine API (collection only: nothing here feeds the model).

Run by .github/workflows/lines.yml (separate from the daily pipeline) every 30 min on game days from
7 AM ET until the last tip. Each run:
  1. ESPN scoreboard (free) -> today's games that have not tipped. None -> exit (no PropLine call).
  2. ESPN game -> PropLine event via prop_events; the PropLine events list (1 request) is called only
     when an open game is unmapped, at most every 2 h. PropLine has no ESPN ids for NBA, so events are
     matched on home/away team (NBA team ids) and tip time within 3 h.
  3. One request per open game (all 8 markets x 6 books in one call), closest tip first, within the
     daily cap (prop_api_usage, per PropLine quota day = UTC date; PropLine's own x-daily-used header
     is respected too).
  4. Main lines only (Underdog: payout_multiplier 1.0 on every side). A (game, book, market, player)
     key is stored when its line/prices/suspension changed since its last stored row; snapshots taken
     <= CLOSING_MIN before tip store every line, flagged is_closing (view prop_closing_lines = last one).
"""
from __future__ import annotations

import datetime as dt
import logging
import re
import os
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from zoneinfo import ZoneInfo

import pandas as pd
import requests

from nbaprops.crosswalk import norm_name
from nbaprops.reference.teams import TEAMS
from nbaprops.sources import espn

log = logging.getLogger(__name__)
ET = ZoneInfo("America/New_York")
BASE = "https://api.prop-line.com/v1"
SPORT = "basketball_nba"
MARKETS = {"player_points": "pts", "player_rebounds": "reb", "player_assists": "ast", "player_threes": "fg3m",
           "player_points_rebounds_assists": "pra", "player_points_rebounds": "pr", "player_points_assists": "pa",
           "player_rebounds_assists": "ra"}
# fanatics added and underdog dropped 2026-10-29; novig (exchange) collected 10-29/30 only, then dropped and its rows
# deleted (user: odd, jumpy prices). Older underdog rows stay in prop_lines.
# fliff added 2026-11-24 (user): shown on the site as an offer, but kept out of the consensus, flags and paper records
# (REFERENCE_ONLY; sql/059) until its prices have been reviewed.
BOOKS = ["draftkings", "fanduel", "betmgm", "pinnacle", "fanatics", "betrivers", "hardrock", "prizepicks", "fliff"]   # +BetRivers, Hard Rock 2026-11-08
REFERENCE_ONLY = ("fliff",)
DAILY_CAP = 950          # shared with sql/073 fast poller + college (was 700 until 2026-12-08)
CLOSING_MIN = 30.0           # snapshots in a game's final 30 min store every line (is_closing)
WINDOW_START = dt.time(7, 0)   # early projections from ~3-6 AM ET (scripts/daily.py); sql/011 matches
EVENTS_EVERY = dt.timedelta(hours=2)
MIN_GAP = dt.timedelta(minutes=10)   # a game snapshotted this recently is skipped (two triggers: Supabase scheduler + backup cron)
PRETIP_MIN = 15.0           # a game this close to tip always gets one snapshot here (the pre-tip trigger), guard or not
MATCH_TOL = dt.timedelta(hours=3)
NBA_TEAM_TO_TRI = {f"nba:{v[0]}": k for k, v in TEAMS.items()}
XWALK = Path(__file__).resolve().parents[1] / "reference" / "player_xwalk.csv"
KEY = ["game_id", "book", "market", "propline_player_id"]
STATE = ["line", "over_price", "under_price", "suspended"]


class PropLine:
    """Minimal client; every HTTP attempt is counted (PropLine meters every request)."""

    def __init__(self, key: str | None = None):
        self.key = (key or os.environ.get("PROPLINE_API_KEY") or "").strip()
        if not self.key:
            raise RuntimeError("PROPLINE_API_KEY not set")
        self.requests = 0
        self.daily_used: int | None = None

    def get(self, path: str, **params) -> tuple[int, dict | list | None]:
        self.requests += 1
        try:
            r = requests.get(f"{BASE}{path}", headers={"X-API-Key": self.key}, params=params, timeout=60)
        except requests.RequestException as e:
            log.warning("PropLine %s: %s", path, type(e).__name__)
            return 0, None
        used = r.headers.get("x-daily-used")
        if used and used.isdigit():
            self.daily_used = max(self.daily_used or 0, int(used))
        return r.status_code, (r.json() if r.status_code == 200 else None)

    def events(self):
        return self.get(f"/sports/{SPORT}/events")

    def event_odds(self, event_id: str):
        return self.get(f"/sports/{SPORT}/events/{event_id}/odds", markets=",".join(MARKETS), bookmakers=",".join(BOOKS))


# ------------------------------------------------------------------ slate / events
def open_games(et_date: dt.date, now_utc: dt.datetime) -> list[dict]:
    """ESPN games on the ET date that have not tipped yet."""
    out = []
    for e in espn.scoreboard(et_date.strftime("%Y%m%d")).get("events", []):
        g = espn.game_row(e)
        tip = pd.Timestamp(g["tip_utc"]).tz_convert("UTC")
        if g["home"] and g["away"] and tip > pd.Timestamp(now_utc) and not g["completed"]:
            out.append({"game_id": g["espn_game_id"], "home": g["home"], "away": g["away"], "tip_utc": tip,
                        "game_date": et_date.isoformat()})
    return out


def match_events(games: list[dict], events: list[dict]) -> dict[str, dict]:
    """ESPN game_id -> PropLine event (same home/away teams, tip within MATCH_TOL; closest wins)."""
    out = {}
    for g in games:
        best = None
        for e in events:
            home, away = NBA_TEAM_TO_TRI.get(e.get("home_team_id")), NBA_TEAM_TO_TRI.get(e.get("away_team_id"))
            if (home, away) != (g["home"], g["away"]) or e.get("is_outright"):
                continue
            gap = abs(pd.Timestamp(e["commence_time"]) - g["tip_utc"])
            if gap <= MATCH_TOL and (best is None or gap < best[0]):
                best = (gap, e)
        if best:
            out[g["game_id"]] = best[1]
    return out


# ------------------------------------------------------------------ players
def player_maps() -> tuple[dict[str, str], dict[str, str]]:
    """('nba:<id>' -> our player_key for every NBA id in the crosswalk, espn id -> nba id incl. aliases)."""
    px = pd.read_csv(XWALK, dtype={"espn_player_id": str, "espn_alt_ids": str})
    nba = {f"nba:{int(n)}": str(int(n)) for n in px["nba_player_id"].dropna()}
    e2n = {e: str(int(n)) for n, e in zip(px["nba_player_id"], px["espn_player_id"]) if isinstance(e, str)}
    for n, alts in zip(px["nba_player_id"], px["espn_alt_ids"].fillna("")):
        e2n.update({a: str(int(n)) for a in alts.split(";") if a})
    return nba, e2n


def roster_names(teams: list[str], e2n: dict[str, str]) -> dict[tuple[str, str], str]:
    """(team, normalized name) -> player_key from live ESPN rosters (free; for players not in the crosswalk)."""
    def one(t):
        try:
            return t, espn.team_roster(TEAMS[t][1])
        except Exception as e:  # noqa: BLE001 - a missing roster only leaves players unmapped
            log.warning("ESPN roster %s: %s", t, e)
            return t, []
    out = {}
    with ThreadPoolExecutor(max_workers=6) as pool:
        for t, athletes in pool.map(one, teams):
            for a in athletes:
                eid = str(a["id"])
                out[(t, norm_name(a.get("displayName") or ""))] = e2n.get(eid, f"e:{eid}")
    return out


def map_player(pid: str, name: str, teams: tuple[str, str], xw: dict, names: dict) -> str | None:
    if pid in xw:
        return xw[pid]
    n = norm_name(name or "")
    for t in teams:
        if (t, n) in names:
            return names[(t, n)]
    return None


# ------------------------------------------------------------------ parsing
def _ts(x):
    return pd.Timestamp(x).isoformat() if x else None


def parse_odds(js: dict, game: dict, fetched_at: dt.datetime, is_closing: bool, xw: dict,
               names: dict) -> tuple[list[dict], set[tuple[str, str]]]:
    """Main-line rows (one per book/market/player/line with both sides' prices) and unmapped players."""
    rows, unmapped = {}, set()
    for b in js.get("bookmakers") or []:
        if b.get("key") not in BOOKS:
            continue
        for m in b.get("markets") or []:
            if m.get("key") not in MARKETS or m.get("line_type", "main") != "main" or m.get("period"):
                continue
            groups: dict[tuple, list[dict]] = {}
            for o in m.get("outcomes") or []:
                if o.get("point") is None or not o.get("player_id") or o.get("line_type", "main") not in (None, "main"):
                    continue
                groups.setdefault((o["player_id"], float(o["point"])), []).append(o)
            for (pid, point), outs in groups.items():
                if b["key"] == "underdog" and any(o.get("payout_multiplier") not in (None, 1.0) for o in outs):
                    continue
                side = {(o.get("name") or "").lower(): o for o in outs}
                if not real_main(b["key"], [(side.get(s) or {}).get("price") for s in ("over", "under")]):
                    continue
                name = outs[0].get("description")
                key = map_player(pid, name, (game["home"], game["away"]), xw, names)
                if key is None:
                    unmapped.add((name, pid))
                changed = [o.get("last_change_at") for o in outs if o.get("last_change_at")]
                rows[(b["key"], m["key"], pid, point)] = {
                    "game_id": game["game_id"], "book": b["key"], "market": MARKETS[m["key"]],
                    "propline_player_id": pid, "player_key": key, "player_name": name, "line": point,
                    "over_price": (side.get("over") or {}).get("price"), "under_price": (side.get("under") or {}).get("price"),
                    "line_type": "main", "suspended": m.get("suspended_at") is not None,
                    "suspended_at": _ts(m.get("suspended_at")), "book_changed_at": _ts(max(changed)) if changed else None,
                    "is_closing": is_closing, "fetched_at": fetched_at.isoformat()}
    return list(rows.values()), unmapped


ALT_KEY = KEY + ["kind"]
_RUNG = re.compile(r"^\s*(\d+)\+")


def parse_alt_odds(js: dict, game: dict, fetched_at: dt.datetime, is_closing: bool, xw: dict,
                   names: dict) -> list[dict]:
    """Alt-line rows (prop_alt_lines, sql/025): sportsbook milestones ("10+ Assists" -> kind milestone, line 9.5,
    over_price only) and alternate over/under lines (PrizePicks goblin/demon in `variant`: the OVER side's type, sql/044). Same request as
    the main lines; players mapped the same way (unmapped ones are already logged by parse_odds)."""
    rows = {}
    for b in js.get("bookmakers") or []:
        if b.get("key") not in BOOKS:
            continue
        for m in b.get("markets") or []:
            kind = m.get("line_type")
            if m.get("key") not in MARKETS or kind not in ("milestone", "alternate") or m.get("period"):
                continue
            groups: dict[tuple, list[dict]] = {}
            for o in m.get("outcomes") or []:
                if not o.get("player_id") or o.get("price") is None:
                    continue
                if kind == "milestone":
                    r = _RUNG.match(o.get("name") or "")
                    if not r:
                        continue
                    point = int(r.group(1)) - 0.5
                elif o.get("point") is None:
                    continue
                else:
                    point = float(o["point"])
                groups.setdefault((o["player_id"], point), []).append(o)
            for (pid, point), outs in groups.items():
                side = {"over": outs[0]} if kind == "milestone" else {(o.get("name") or "").lower(): o for o in outs}
                prices = [(side.get(s) or {}).get("price") for s in ("over", "under")]
                if not all(p is None or abs(float(p)) <= MAX_PRICE * 10 for p in prices):   # placeholders only;
                    continue                                                              # ladders run long
                name = outs[0].get("description")
                key = map_player(pid, name, (game["home"], game["away"]), xw, names)
                changed = [o.get("last_change_at") for o in outs if o.get("last_change_at")]
                rows[(b["key"], m["key"], kind, pid, point)] = {
                    "game_id": game["game_id"], "book": b["key"], "market": MARKETS[m["key"]], "kind": kind,
                    "variant": (side.get("over") or outs[0]).get("dfs_odds_type"), "propline_player_id": pid, "player_key": key,
                    "line": point, "over_price": prices[0], "under_price": prices[1], "suspended": m.get("suspended_at") is not None,
                    "book_changed_at": _ts(max(changed)) if changed else None, "is_closing": is_closing,
                    "fetched_at": fetched_at.isoformat()}
    return list(rows.values())


MAX_PRICE = 2000          # any book: beyond this a price is a placeholder, not an offer
EXCHANGES: dict[str, int] = {}  # per-book tighter cap (novig had 500: lopsided leftover orders like +733 / -99900)


def real_main(book: str, prices: list) -> bool:
    """False for a row that isn't a real main line: a placeholder price, or an exchange's lopsided side."""
    cap = EXCHANGES.get(book, MAX_PRICE)
    return all(p is None or abs(float(p)) <= cap for p in prices)


def _clean(v):
    return None if v is None or (isinstance(v, float) and v != v) else v


def classify(rows: list[dict], last: pd.DataFrame, closing: bool, key: list[str] = KEY) -> list[dict]:
    """Rows to store, each with change_kind (see sql/005). A key is stored when its set of
    (line, prices, suspended) differs from its last stored set (all its rows, so the stored state stays
    complete); a closing snapshot stores every row. Kinds: opening (no earlier row for the key), line (line
    not in the previous set), suspension (same line, flag flipped), price (only prices moved), unchanged."""
    prev: dict[tuple, dict[float, tuple]] = {}
    if len(last):
        for r in last.to_dict("records"):
            prev.setdefault(tuple(r[c] for c in key), {})[float(r["line"])] = (
                _clean(r["over_price"]), _clean(r["under_price"]), bool(r["suspended"]))
    cur: dict[tuple, dict[float, tuple]] = {}
    for r in rows:
        cur.setdefault(tuple(r[c] for c in key), {})[float(r["line"])] = (
            _clean(r["over_price"]), _clean(r["under_price"]), bool(r["suspended"]))
    out = []
    for r in rows:
        k = tuple(r[c] for c in key)
        p = prev.get(k)
        if not closing and p == cur[k]:
            continue
        state = cur[k][float(r["line"])]
        if p is None:
            kind = "opening"
        elif float(r["line"]) not in p:
            kind = "line"
        elif state[2] != p[float(r["line"])][2]:
            kind = "suspension"
        elif state != p[float(r["line"])]:
            kind = "price"
        else:
            kind = "unchanged"
        out.append({**r, "change_kind": kind})
    return out


def has_column(store, table: str, col: str) -> bool:
    try:
        store.read(table, col, {"game_id": "eq.-"})
        return True
    except Exception:  # noqa: BLE001 - PostgREST 400 for an unknown column
        return False


def recent_snapshots(store, game_ids: list[str], now_utc: dt.datetime) -> dict[str, float]:
    """game_id -> minutes to tip of its latest successful snapshot, for games snapshotted within MIN_GAP."""
    if not game_ids:
        return {}
    s = store.read("prop_snapshots", "game_id,fetched_at,minutes_to_tip,http_status", {"game_id": f"in.({','.join(game_ids)})"})
    if not len(s):
        return {}
    s = s[(pd.to_numeric(s["http_status"]) == 200)
          & (pd.to_datetime(s["fetched_at"], utc=True) > pd.Timestamp(now_utc) - MIN_GAP)].sort_values("fetched_at")
    return {g: float(m) for g, m in zip(s["game_id"], s["minutes_to_tip"])}


def due_anyway(last_mtt: float, mtt: float) -> bool:
    """A recently snapshotted game still runs when it has just crossed into its closing window (<= CLOSING_MIN) or
    into the pre-tip window (<= PRETIP_MIN, the Supabase pre-tip trigger ~10 min before tip) since that snapshot."""
    return any(last_mtt > w >= mtt for w in (CLOSING_MIN, PRETIP_MIN))


_LAST_VIEW: dict[str, bool] = {}


def last_view(store, table: str = "prop_lines") -> str:
    """<table>_last (sql/017, sql/025: only each key's latest rows) on Supabase once it exists, else the table."""
    if getattr(store, "name", "") != "supabase":
        return table
    if table not in _LAST_VIEW:
        from nbaprops import db
        _LAST_VIEW[table] = db.exists(f"{table}_last")
    return f"{table}_last" if _LAST_VIEW[table] else table


def alt_enabled(store) -> bool:
    """prop_alt_lines exists (sql/025); locally always."""
    if getattr(store, "name", "") != "supabase":
        return True
    if "alt" not in _LAST_VIEW:
        from nbaprops import db
        _LAST_VIEW["alt"] = db.exists("prop_alt_lines")
    return _LAST_VIEW["alt"]


def last_stored(store, game_ids: list[str], table: str = "prop_lines", key: list[str] = KEY) -> pd.DataFrame:
    """Each key's most recent stored rows (all lines of its latest fetched_at) for these games."""
    if not game_ids:
        return pd.DataFrame()
    d = store.read(last_view(store, table), ",".join(key + STATE + ["fetched_at"]), {"game_id": f"in.({','.join(game_ids)})"})
    if not len(d):
        return d
    d["line"] = d["line"].astype(float)
    for c in ("over_price", "under_price"):
        d[c] = pd.to_numeric(d[c]).astype("Int64").astype(object).where(d[c].notna(), None)
    latest = d.groupby(key)["fetched_at"].transform("max")
    return d[d["fetched_at"] == latest]


# ------------------------------------------------------------------ run
def run(store, now_utc: dt.datetime | None = None, et_date: dt.date | None = None, client: PropLine | None = None,
        cap: int = DAILY_CAP) -> dict:
    """One collection run. Returns a summary dict (also written to prop_runs unless nothing was due)."""
    started = dt.datetime.now(dt.timezone.utc)
    now_utc = now_utc or started
    now_et = now_utc.astimezone(ET)
    et_date = et_date or now_et.date()
    run_id = f"{et_date}_lines_{now_utc:%Y%m%dT%H%M%SZ}"
    out = {"run_id": run_id, "et_date": et_date.isoformat(), "started_utc": now_utc.isoformat(), "games": []}
    if now_et.date() == et_date and now_et.time() < WINDOW_START:
        return {**out, "status": "before_window"}
    games = open_games(et_date, now_utc)
    if not games:
        return {**out, "status": "no_games"}

    client = client or PropLine()
    usage_date = now_utc.date().isoformat()
    u = store.read("prop_api_usage", "*", {"usage_date": f"eq.{usage_date}"})
    usage = {"usage_date": usage_date, "requests": 0, "cap": cap, "propline_used": None, "cap_hit_utc": None,
             "events_called_utc": None}
    if len(u):
        usage.update({k: (v if pd.notna(v) else None) for k, v in u.iloc[0].to_dict().items()})
    used = max(int(usage["requests"]), int(usage["propline_used"] or 0))

    mapped = store.read("prop_events", "game_id,propline_event_id", {"game_id": f"in.({','.join(g['game_id'] for g in games)})"})
    ev = dict(zip(mapped["game_id"], mapped["propline_event_id"])) if len(mapped) else {}
    missing = [g for g in games if g["game_id"] not in ev]
    last_events = pd.Timestamp(usage["events_called_utc"]) if usage["events_called_utc"] else None
    info = {}
    if missing and used < cap and (last_events is None or pd.Timestamp(now_utc) - last_events >= EVENTS_EVERY):
        status, events = client.events()
        usage["events_called_utc"] = now_utc.isoformat()
        if status == 200:
            m = match_events(missing, events)
            new = [{"game_id": gid, "propline_event_id": str(e["id"]), "game_date": next(g["game_date"] for g in missing if g["game_id"] == gid),
                    "tip_utc": e["commence_time"], "home": next(g["home"] for g in missing if g["game_id"] == gid),
                    "away": next(g["away"] for g in missing if g["game_id"] == gid), "mapped_utc": now_utc.isoformat()}
                   for gid, e in m.items()]
            if new:
                store.upsert("prop_events", pd.DataFrame(new))
            ev.update({r["game_id"]: r["propline_event_id"] for r in new})
        info["events_list"] = f"HTTP {status}"
    unmatched = [f"{g['away']}@{g['home']}" for g in games if g["game_id"] not in ev]

    todo = sorted([g for g in games if g["game_id"] in ev], key=lambda g: g["tip_utc"])
    # skip a game snapshotted < MIN_GAP ago, unless it has since entered its closing or pre-tip window
    recent = recent_snapshots(store, [g["game_id"] for g in todo], now_utc)
    dup = [g for g in todo if g["game_id"] in recent
           and not due_anyway(recent[g["game_id"]], (g["tip_utc"] - pd.Timestamp(now_utc)).total_seconds() / 60)]
    todo = [g for g in todo if g not in dup]
    room = max(cap - used - client.requests, 0)
    skipped = todo[room:]
    todo = todo[:room]
    if skipped and not usage.get("cap_hit_utc"):
        usage["cap_hit_utc"] = now_utc.isoformat()

    xw, e2n = player_maps()
    last = last_stored(store, [g["game_id"] for g in todo])
    alts_on = alt_enabled(store)
    last_alt = last_stored(store, [g["game_id"] for g in todo], "prop_alt_lines", ALT_KEY) if alts_on else pd.DataFrame()

    def fetch(g):
        fetched = now_utc + (dt.datetime.now(dt.timezone.utc) - started)    # run clock (tests pass now_utc)
        status, js = client.event_odds(ev[g["game_id"]])
        return g, fetched, status, js

    with ThreadPoolExecutor(max_workers=4) as pool:
        results = list(pool.map(fetch, todo))
    inserts, unmapped, snaps, unchanged, alt_inserts = [], set(), [], 0, []
    live, fetched_games = set(), set()        # offers in THIS run's feed (alerts: a stored row can be hours stale)
    names: dict = {}
    for g, fetched, status, js in results:
        mtt = (g["tip_utc"] - pd.Timestamp(fetched)).total_seconds() / 60
        closing = mtt <= CLOSING_MIN
        parse = lambda: parse_odds(js or {}, g, fetched, closing, xw, names)
        rows, um = parse() if status == 200 else ([], set())
        if um and not all((t, "") in names for t in (g["home"], g["away"])):   # new players: live ESPN rosters
            names.update(roster_names([g["home"], g["away"]], e2n))
            names.update({(t, ""): "" for t in (g["home"], g["away"])})
            rows, um = parse()
        keep = classify(rows, last[last["game_id"] == g["game_id"]] if len(last) else last, closing)
        if status == 200:
            fetched_games.add(str(g["game_id"]))
            live.update(live_key(r) for r in rows if not r.get("suspended"))
        if alts_on and status == 200:
            # change-only even in the closing window (ladders are ~4x the main lines); rows there carry is_closing
            alt = parse_alt_odds(js or {}, g, fetched, closing, xw, names)
            alt_inserts += classify(alt, last_alt[last_alt["game_id"] == g["game_id"]] if len(last_alt) else last_alt,
                                    False, ALT_KEY)
        inserts += keep
        unchanged += len(rows) - len(keep)
        unmapped |= um
        snaps.append({"run_id": run_id, "game_id": g["game_id"], "propline_event_id": str(ev[g["game_id"]]),
                      "tip_utc": g["tip_utc"].isoformat(), "fetched_at": fetched.isoformat(),
                      "minutes_to_tip": round(mtt, 1), "is_closing": closing, "http_status": status,
                      "lines_seen": len(rows), "rows_inserted": len(keep)})
        out["games"].append({"game": f"{g['away']}@{g['home']}", "tip_et": g["tip_utc"].tz_convert(ET).strftime("%H:%M"),
                             "minutes_to_tip": round(mtt, 1), "closing": closing, "http": status,
                             "lines": len(rows), "inserted": len(keep)})
    usage.update(requests=int(usage["requests"]) + client.requests, cap=cap, updated_utc=now_utc.isoformat(),
                 propline_used=client.daily_used if client.daily_used is not None else usage.get("propline_used"))
    status = "cap_reached" if skipped and not todo else ("ok" if all(s["http_status"] == 200 for s in snaps) else "partial")
    summary = {"run_id": run_id, "et_date": et_date.isoformat(), "started_utc": now_utc.isoformat(),
               "finished_utc": (now_utc + (dt.datetime.now(dt.timezone.utc) - started)).isoformat(), "status": status, "games_open": len(games),
               "requests": client.requests, "rows_inserted": len(inserts), "rows_unchanged": unchanged,
               "unmapped": "; ".join(f"{n}|{p}" for n, p in sorted(unmapped, key=str)) or None,
               "detail": "; ".join([f"{k}: {v}" for k, v in info.items()]
                                   + ([f"no PropLine event: {', '.join(unmatched)}"] if unmatched else [])
                                   + ([f"snapshotted < {MIN_GAP.seconds // 60} min ago: "
                                       f"{', '.join(g['away'] + '@' + g['home'] for g in dup)}"] if dup else [])
                                   + ([f"cap {cap} reached: skipped {', '.join(g['away'] + '@' + g['home'] for g in skipped)}"]
                                      if skipped else [])) or None}
    seen = {}
    for r in inserts:
        seen[r["propline_player_id"]] = (r["player_name"], r["player_key"])
    if seen:
        prev = store.read("prop_players", "propline_player_id,first_seen_utc",
                          {"propline_player_id": f"in.({','.join(seen)})"})
        first = dict(zip(prev["propline_player_id"], prev["first_seen_utc"])) if len(prev) else {}
        store.upsert("prop_players", pd.DataFrame([{"propline_player_id": p, "player_name": n, "player_key": k,
                                                    "first_seen_utc": first.get(p, now_utc.isoformat()),
                                                    "last_seen_utc": now_utc.isoformat()} for p, (n, k) in seen.items()]))
    pl = pd.DataFrame(inserts).drop(columns="player_name") if inserts else pd.DataFrame()
    if len(pl) and not has_column(store, "prop_lines", "change_kind"):
        pl = pl.drop(columns="change_kind")          # before sql/005: rows stay unclassified (never pruned)
    store.insert("prop_lines", pl)
    if alt_inserts:
        store.insert("prop_alt_lines", pd.DataFrame(alt_inserts))
    summary["detail"] = "; ".join(x for x in [summary["detail"], f"alt rows {len(alt_inserts)}" if alts_on else None] if x) or None
    store.upsert("prop_snapshots", pd.DataFrame(snaps))
    store.upsert("prop_api_usage", pd.DataFrame([usage]))
    store.upsert("prop_runs", pd.DataFrame([summary]))
    return {**out, **summary, "usage_today": usage["requests"], "propline_used": usage.get("propline_used"),
            "rows": inserts, "live": live, "fetched_games": fetched_games}


def live_key(r) -> tuple:
    """(game, book, market, player, line) of an offer, to check it was in the latest feed."""
    return (str(r["game_id"]), r["book"], r["market"], r.get("player_key"), round(float(r["line"]), 1))


def refresh_dashboard(et_date: dt.date) -> str:
    """Recompute the stored dashboard rows of the date's games (sql/014 refresh_dashboard_store). Never fails the run:
    on an error or timeout Supabase's dashboard tick (every 5 min) sees this finished run and refreshes anyway."""
    from nbaprops import db
    try:
        r = db.rpc("refresh_dashboard_store", p_dates=[et_date.isoformat()], p_caller="lines")
        return f"Dashboard store refreshed: {r.get('games')} games in {r.get('ms')} ms."
    except Exception as e:     # noqa: BLE001 (HTTP error, timeout, sql/014 not applied yet)
        code = getattr(getattr(e, "response", None), "status_code", None)
        log.warning("dashboard refresh failed: %s %s", type(e).__name__, code or "")
        return f"Dashboard store refresh failed ({type(e).__name__} {code or ''}); the Supabase tick retries within 5 min."


# ------------------------------------------------------------------ weekly prune (archive first)
KEEP_DAYS = 90                          # was 14 until Supabase Pro (2026-10-29)
BUCKET = "archive"
ARCHIVE_DIR = "prop_lines_archive"
PK = KEY + ["line", "fetched_at"]
PRUNE_FILTER = {"change_kind": "eq.price", "is_closing": "is.false"}   # only price-only ticks, never closing
# Alternate lines (sql/025) grew ~60 MB a day (2026-11-08): same archive-verify-delete, after 14 days.
ALT_KEEP_DAYS = 14
ALT_ARCHIVE_DIR = "prop_alt_lines_archive"
ALT_PK = ["game_id", "book", "market", "propline_player_id", "kind", "line", "fetched_at"]


class SupabaseBucket:
    def put(self, path: str, data: bytes) -> None:
        from nbaprops import db
        db.storage_put(BUCKET, path, data)

    def get(self, path: str) -> bytes | None:
        from nbaprops import db
        return db.storage_get(BUCKET, path)


class LocalBucket:
    def __init__(self, root: Path):
        self.root = Path(root)

    def put(self, path: str, data: bytes) -> None:
        p = self.root / BUCKET / path
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_bytes(data)

    def get(self, path: str) -> bytes | None:
        p = self.root / BUCKET / path
        return p.read_bytes() if p.exists() else None


def iso_week(d: dt.date) -> str:
    y, w, _ = d.isocalendar()
    return f"{y}-W{w:02d}"


def _pk_frame(df: pd.DataFrame, pk: list[str] = PK) -> pd.DataFrame:
    k = df[pk].copy()
    k["line"] = k["line"].astype(float)
    k["fetched_at"] = pd.to_datetime(k["fetched_at"], utc=True)
    return k


def prune(store, bucket, now_utc: dt.datetime | None = None, keep_days: int = KEEP_DAYS,
          weeks: set[str] | None = None, archive_dir: str = ARCHIVE_DIR, table: str = "prop_lines",
          pk: list[str] = PK) -> list[dict]:
    """Archive, verify, then delete price-only ticks of every ISO week whose games are all older than
    keep_days (ET dates). Opening rows, line moves, suspension flips, closing rows and unclassified rows
    are never touched. Each week: rows -> Parquet (zstd) at archive/prop_lines_archive/<week>.parquet
    (merged with an existing file), re-downloaded and counted, and deleted only if every row is in it.
    weeks / archive_dir: restrict to those ISO weeks / write elsewhere (live self-test only).
    table / pk: prop_alt_lines with ALT_PK, ALT_ARCHIVE_DIR and ALT_KEEP_DAYS (prune_alt)."""
    import io
    now_utc = now_utc or dt.datetime.now(dt.timezone.utc)
    cutoff = now_utc.astimezone(ET).date() - dt.timedelta(days=keep_days)
    ev = store.read("prop_events", "game_id,game_date")
    if not len(ev):
        return []
    ev["game_date"] = pd.to_datetime(ev["game_date"]).dt.date
    ev["week"] = ev["game_date"].map(iso_week)
    week_end = ev["game_date"].map(lambda d: d + dt.timedelta(days=6 - d.weekday()))
    ev = ev[(week_end <= cutoff) & (ev["week"].isin(weeks) if weeks is not None else True)]
    logs = []
    for week, g in sorted(ev.groupby("week")):
        started = dt.datetime.now(dt.timezone.utc).isoformat()
        # one game at a time: alternate lines run ~200k price ticks a day, too many for one filtered query
        parts = [store.read(table, "*", {"game_id": f"eq.{gid}", **PRUNE_FILTER}) for gid in sorted(g["game_id"])]
        parts = [x for x in parts if len(x)]
        rows = pd.concat(parts, ignore_index=True) if parts else pd.DataFrame()
        if not len(rows):
            continue
        path = f"{archive_dir}/{week}.parquet"
        old = bucket.get(path)
        frame = pd.concat([pd.read_parquet(io.BytesIO(old)), rows], ignore_index=True) if old else rows.copy()
        frame["line"] = frame["line"].astype(float)
        frame["fetched_at"] = pd.to_datetime(frame["fetched_at"], utc=True)
        frame = frame.drop_duplicates(pk).sort_values(pk).reset_index(drop=True)
        buf = io.BytesIO()
        frame.to_parquet(buf, index=False, compression="zstd")
        bucket.put(path, buf.getvalue())
        back = bucket.get(path)
        check = pd.read_parquet(io.BytesIO(back)) if back else pd.DataFrame(columns=pk)
        in_file = len(check)
        have = set(map(tuple, _pk_frame(check, pk).astype(str).values.tolist())) if in_file else set()
        need = set(map(tuple, _pk_frame(rows, pk).astype(str).values.tolist()))
        log = {"week": week, "file_path": f"{BUCKET}/{path}", "games": len(g), "rows_archived": len(rows),
               "rows_in_file": in_file, "rows_deleted": 0, "started_utc": started}
        if in_file != len(frame) or not need <= have:
            log.update(status="verify_failed", detail=f"file has {in_file} rows, expected {len(frame)}; "
                                                      f"{len(need - have)} rows to delete missing from it")
        else:
            last = pd.to_datetime(rows["fetched_at"], utc=True).max().isoformat()
            deleted = sum(store.delete(table, {"game_id": f"eq.{gid}", **PRUNE_FILTER, "fetched_at": f"lte.{last}"})
                          for gid in sorted(rows["game_id"].unique()))
            log.update(rows_deleted=deleted, status="ok" if deleted == len(rows) else "delete_mismatch",
                       detail=None if deleted == len(rows) else f"deleted {deleted}, archived {len(rows)}")
        log["finished_utc"] = dt.datetime.now(dt.timezone.utc).isoformat()
        store.upsert("prop_prunes", pd.DataFrame([log]))
        logs.append(log)
    return logs


def prune_alt(store, bucket, now_utc: dt.datetime | None = None, keep_days: int = ALT_KEEP_DAYS) -> list[dict]:
    """prune() for prop_alt_lines: price-only, non-closing alternate / milestone ticks of weeks older than 14 days ->
    archive/prop_alt_lines_archive/<week>.parquet, verified, then deleted. Opening rows, line moves, suspension flips and
    rows fetched in a closing window stay."""
    if hasattr(store, "exists") and not store.exists("prop_alt_lines"):
        return []
    return prune(store, bucket, now_utc=now_utc, keep_days=keep_days, archive_dir=ALT_ARCHIVE_DIR,
                 table="prop_alt_lines", pk=ALT_PK)
