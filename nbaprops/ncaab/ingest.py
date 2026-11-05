"""Daily NCAAM data job (scripts/ncaab.py daily; also run once a day inside the morning lines.yml run):
  1. ESPN scoreboards for the last `days` dates + the next AHEAD days -> ncaab_teams, ncaab_games (scores, neutral site, venue),
     ncaab_lines_hist (ESPN's DraftKings line from the scoreboard, with the opening number).
  2. Team box scores (ESPN summary) for final games that have none yet -> ncaab_team_games (+ summary pickcenter lines).
  3. PropLine team names -> ESPN teams (ncaab_team_xwalk) and PropLine events -> ESPN games (ncaab_events.game_id).
     Unmapped names stay in the crosswalk with espn_team_id null (logged, never dropped).
Never raises into the NBA lines run: the caller catches and reports.
"""
from __future__ import annotations

import datetime as dt
import logging
import re
import unicodedata
from concurrent.futures import ThreadPoolExecutor

import pandas as pd

from nbaprops import db
from nbaprops.ncaab import espn

log = logging.getLogger(__name__)
MATCH_TOL = pd.Timedelta(hours=3)
# PropLine name (normalized) -> ESPN location (normalized), where the two spell a school differently
ALIASES = {"iu indy": "iu indianapolis", "tennessee martin": "ut martin", "ut martin": "ut martin",
           "seattle": "seattle u", "southeastern louisiana": "se louisiana", "southern university": "southern"}
AHEAD = 3     # scoreboard days ahead of today: PropLine lists events ~3 days out


def norm(s: str | None) -> str:
    s = unicodedata.normalize("NFKD", s or "").encode("ascii", "ignore").decode().lower()
    s = s.replace("&", " and ").replace("'", "")
    s = re.sub(r"\bst\b\.?", "state", s)          # 'St.' -> 'state' on both sides, so 'St. John's' still matches
    return re.sub(r"[^a-z0-9]+", " ", s).strip()


def team_aliases(teams: pd.DataFrame) -> dict[str, set[str]]:
    """normalized name -> ESPN team ids (display name, location, location + name)."""
    out: dict[str, set[str]] = {}
    for t in teams.to_dict("records"):
        for n in {t.get("display_name"), t.get("location"), f"{t.get('location') or ''} {t.get('name') or ''}"}:
            k = norm(n)
            if k:
                out.setdefault(k, set()).add(str(t["espn_team_id"]))
    return out


def map_teams(events: pd.DataFrame, teams: pd.DataFrame, games: pd.DataFrame, known: dict[str, str | None]) -> dict:
    """PropLine name -> (espn_team_id | None, method). Unique normalized-name matches first; then a game match: an
    event whose opponent is mapped and an ESPN game of that opponent tipping within 3 h gives the other team."""
    alias = team_aliases(teams)
    out = {n: (t, "known") for n, t in known.items() if isinstance(t, str) and t}   # null comes back as NaN (truthy)
    names = set(events["home_team"]) | set(events["away_team"])
    for n in names:
        if n in out:
            continue
        ids = alias.get(ALIASES.get(norm(n), norm(n)), set())
        if len(ids) == 1:
            out[n] = (next(iter(ids)), "normalized")
    g = games.copy()
    g["tip"] = pd.to_datetime(g["tip_utc"], utc=True)
    for _ in range(2):                               # two passes: a game match can unlock another
        for e in events.to_dict("records"):
            for me, other in (("home_team", "away_team"), ("away_team", "home_team")):
                if e[me] in out or e[other] not in out or out[e[other]][0] is None:
                    continue
                oid = out[e[other]][0]
                tip = pd.Timestamp(e["commence_utc"])
                tip = tip.tz_localize("UTC") if tip.tzinfo is None else tip
                cand = g[((g["home_id"] == oid) | (g["away_id"] == oid)) & ((g["tip"] - tip).abs() <= MATCH_TOL)]
                if len(cand) == 1:
                    c = cand.iloc[0]
                    out[e[me]] = (c["away_id"] if c["home_id"] == oid else c["home_id"], "game_match")
    for n in names:
        out.setdefault(n, (None, None))
    return out


def map_events(events: pd.DataFrame, xw: dict, games: pd.DataFrame) -> dict[str, str]:
    """propline_event_id -> ESPN game_id (both teams mapped, either home/away order, tip within 3 h)."""
    g = games.copy()
    g["tip"] = pd.to_datetime(g["tip_utc"], utc=True)
    out = {}
    for e in events.to_dict("records"):
        h, a = (xw.get(e["home_team"]) or (None,))[0], (xw.get(e["away_team"]) or (None,))[0]
        if not h or not a:
            continue
        tip = pd.Timestamp(e["commence_utc"])
        tip = tip.tz_localize("UTC") if tip.tzinfo is None else tip
        c = g[(((g["home_id"] == h) & (g["away_id"] == a)) | ((g["home_id"] == a) & (g["away_id"] == h)))
              & ((g["tip"] - tip).abs() <= MATCH_TOL)]
        if len(c):
            out[str(e["propline_event_id"])] = str(c.iloc[(c["tip"] - tip).abs().argmin()]["game_id"])
    return out


def run(today: dt.date | None = None, days: int = 7) -> dict:
    today = today or dt.datetime.now(espn.ET).date()
    info: dict = {}
    games, teams, lines = [], {}, []
    for d in [today - dt.timedelta(days=i) for i in range(days, -AHEAD - 1, -1)]:
        try:
            g, t, ln = espn.game_rows(espn.scoreboard(d))
        except Exception as e:                       # noqa: BLE001 - one bad date never stops the rest
            log.warning("scoreboard %s: %s", d, e)
            continue
        games += g
        teams.update({x["espn_team_id"]: x for x in t})
        lines += ln
    gdf = pd.DataFrame(games).drop_duplicates("game_id", keep="last")
    try:                                             # the full Division I list (scoreboards miss idle teams)
        for t in espn.teams():
            teams.setdefault(t["espn_team_id"], t)
    except Exception as e:                           # noqa: BLE001
        log.warning("teams list: %s", e)
    if len(teams):
        db.upsert("ncaab_teams", pd.DataFrame(teams.values()).assign(updated_utc=dt.datetime.now(dt.timezone.utc).isoformat()),
                  "espn_team_id")
    if len(gdf):
        db.upsert("ncaab_games", gdf.assign(updated_utc=dt.datetime.now(dt.timezone.utc).isoformat()), "game_id")
    if lines:
        db.upsert("ncaab_lines_hist", pd.DataFrame(lines).drop_duplicates(["game_id", "provider"], keep="last"), "game_id,provider")
    info["games"] = len(gdf)

    # 2. box scores for final games without one
    final = gdf[gdf["status"] == "STATUS_FINAL"]["game_id"].tolist() if len(gdf) else []
    have = set()
    for i in range(0, len(final), 100):
        h = db.select("ncaab_team_games", "game_id", {"game_id": f"in.({','.join(final[i:i + 100])})"})
        have |= set(h["game_id"]) if len(h) else set()
    todo = [g for g in final if g not in have]

    def box(gid):
        try:
            s = espn.summary(gid)
            return espn.team_box(gid, s), espn.lines_from_summary(gid, s)
        except Exception as e:                       # noqa: BLE001
            log.warning("summary %s: %s", gid, e)
            return [], []
    with ThreadPoolExecutor(8) as ex:
        res = list(ex.map(box, todo))
    rows = [r for b, _ in res for r in b]
    if rows:
        db.upsert("ncaab_team_games", pd.DataFrame(rows), "game_id,team_id")
    info["box_scores"] = f"{len(rows) // 2} of {len(todo)} new finals"

    # 3. crosswalk + event mapping
    ev = db.select("ncaab_events", "*", {"commence_utc": f"gte.{(today - dt.timedelta(days=days)).isoformat()}"})
    if len(ev):
        tdf = db.select("ncaab_teams", "*")
        allg = db.select("ncaab_games", "game_id,tip_utc,home_id,away_id", {"game_date": f"gte.{today - dt.timedelta(days=days + 1)}"})
        known_df = db.select("ncaab_team_xwalk", "*")
        known = dict(zip(known_df["propline_name"], known_df["espn_team_id"])) if len(known_df) else {}
        xw = map_teams(ev, tdf, allg, known)
        now = dt.datetime.now(dt.timezone.utc).isoformat()
        new = [{"propline_name": n, "espn_team_id": t, "method": m, "updated_utc": now}
               for n, (t, m) in xw.items() if m != "known"]
        if new:
            db.upsert("ncaab_team_xwalk", pd.DataFrame(new), "propline_name")
        em = map_events(ev, xw, allg)
        upd = ev[ev["propline_event_id"].astype(str).isin(em)].copy()
        upd["game_id"] = upd["propline_event_id"].astype(str).map(em)
        if len(upd):
            db.upsert("ncaab_events", upd, "propline_event_id")
        unmapped = sorted(n for n, (t, _) in xw.items() if not isinstance(t, str))
        info["xwalk"] = f"{sum(isinstance(t, str) for t, _ in xw.values())} of {len(xw)} PropLine teams mapped"
        info["events"] = f"{len(em)} of {len(ev)} events matched to ESPN games"
        if unmapped:
            info["unmapped"] = ", ".join(unmapped[:25]) + (" ..." if len(unmapped) > 25 else "")
    return info
