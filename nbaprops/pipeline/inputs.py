"""Daily pipeline inputs: slate, rosters, injury status, spread/total snapshots.

Live runs fetch everything now (ESPN + official injury PDFs). Replays reconstruct what was knowable at
the simulated as-of time: rosters from that game's box-score listing (all listed players, incl. DNPs),
the official injury report with report time <= as-of, and ESPN's untimestamped pregame line (closing:
known leak). ESPN roster injury flags are live-only (no history), so replays never use them.
"""
from __future__ import annotations

import datetime as dt
import logging
from pathlib import Path
from zoneinfo import ZoneInfo

import pandas as pd
import requests

from nbaprops import tables
from nbaprops.crosswalk import norm_name
from nbaprops.reference.arenas import TEAM_HOME_VENUE, VENUES
from nbaprops.reference.teams import TEAMS
from nbaprops.sources import espn, injury_report as ir

log = logging.getLogger(__name__)
ET = ZoneInfo("America/New_York")
REF = Path(__file__).resolve().parents[2] / "reference"
TRICODE_TO_ESPN_ID = {k: v[1] for k, v in TEAMS.items()}
FULLNAME_TO_TRICODE = {v[3]: k for k, v in TEAMS.items()}

# [SP] placeholder P(play) until the Milestone 5 logistic table replaces it
P_PLAY = {"Out": 0.0, "Doubtful": 0.08, "Questionable": 0.55, "Probable": 0.93, "Available": 1.0}
ESPN_STATUS = {"Out": "Out", "Suspension": "Out", "Day-To-Day": "Questionable", "Doubtful": "Doubtful",
               "Questionable": "Questionable", "Probable": "Probable"}


def season_of(d: dt.date) -> str:
    y = d.year if d.month >= 8 else d.year - 1
    return f"{y}-{(y + 1) % 100:02d}"


def venue(event: dict, home: str) -> tuple[str | None, bool]:
    """(ESPN venue id, neutral site) from a scoreboard event; an unknown venue falls back to the home arena
    (as tables.game_record does), so today's travel / time-zone / altitude context can be computed."""
    comp = event["competitions"][0]
    vid = str((comp.get("venue") or {}).get("id") or "") or None
    return (vid if vid in VENUES else TEAM_HOME_VENUE.get(home)), bool(comp.get("neutralSite"))


def slate(date: dt.date) -> list[dict]:
    """ESPN scoreboard games for an ET date, with season label, ET game_date and venue."""
    out = []
    for e in espn.scoreboard(date.strftime("%Y%m%d")).get("events", []):
        r = espn.game_row(e)
        if r["home"] and r["away"]:
            vid, neutral = venue(e, r["home"])
            out.append({**r, "season": season_of(date), "game_date": date.isoformat(), "venue_id": vid,
                        "neutral_site": neutral})
    return out


def crosswalk() -> tuple[dict[str, int], dict[int, str]]:
    """espn_player_id -> nba_player_id (incl. alias ids), nba -> primary espn id."""
    px = pd.read_csv(REF / "player_xwalk.csv", dtype={"espn_player_id": str, "espn_alt_ids": str})
    px = px[px["espn_player_id"].notna()]
    e2n = {e: int(n) for n, e in zip(px["nba_player_id"], px["espn_player_id"])}
    for n, alts in zip(px["nba_player_id"], px["espn_alt_ids"].fillna("")):
        e2n.update({a: int(n) for a in alts.split(";") if a})
    return e2n, {int(n): e for n, e in zip(px["nba_player_id"], px["espn_player_id"])}


# ------------------------------------------------------------------ rosters
def live_rosters(teams: list[str]) -> pd.DataFrame:
    rows, now = [], dt.datetime.now(dt.timezone.utc)
    for tri in teams:
        for a in espn.team_roster(TRICODE_TO_ESPN_ID[tri]):
            inj = (a.get("injuries") or [{}])[0]
            rows.append({"team": tri, "espn_player_id": str(a["id"]), "player_name": a.get("displayName"),
                         "position": (a.get("position") or {}).get("abbreviation"), "jersey": a.get("jersey"),
                         "espn_injury_status": inj.get("status"),
                         "espn_injury_date": pd.Timestamp(inj["date"]) if inj.get("date") else pd.NaT,
                         "source": "espn_roster", "fetched_at_utc": now})
    return pd.DataFrame(rows)


def box_rosters(game_ids: list[str], get_summary) -> pd.DataFrame:
    """Replay: everyone ESPN listed for the game (played or not). Box listings = the active roster that night."""
    rows = []
    for gid in game_ids:
        try:
            summ = get_summary(gid)
        except requests.HTTPError:
            log.warning("replay roster: no ESPN summary for %s", gid)
            continue
        for r in espn.parse_boxscore(summ):
            if r["espn_player_id"]:
                rows.append({"team": r["team"], "espn_player_id": str(r["espn_player_id"]),
                             "player_name": r["player_name"], "position": None, "jersey": r.get("jersey"),
                             "espn_injury_status": None, "espn_injury_date": pd.NaT, "source": "box_listing",
                             "fetched_at_utc": dt.datetime.now(dt.timezone.utc)})
    return pd.DataFrame(rows)


def add_report_players(roster: pd.DataFrame, report: tuple[list[ir.InjuryRow], str | None], target_date: dt.date,
                       hist_pg: pd.DataFrame, hist_games: pd.DataFrame, season: str) -> pd.DataFrame:
    """Replay only. The box listing omits inactive players, but the live ESPN roster lists everyone (injured too), so
    their report status counts toward teammates' vacated minutes. Adds this date's report players missing from the
    listing, resolved by name to a player listed earlier this season (same team first, then any team: trades)."""
    rows = [r for r in report[0] if r.game_date == target_date.isoformat() and r.status != "NOT_YET_SUBMITTED"]
    if not rows:
        return roster
    sg = set(hist_games.loc[hist_games["season"] == season, "game_id"])
    h = hist_pg[hist_pg["game_id"].isin(sg)][["game_id", "espn_player_id", "player_name", "team"]].copy()
    h = h[~h["espn_player_id"].astype(str).str.startswith("nba:")]
    h["key"] = h["player_name"].fillna("").map(norm_name)
    h = h.merge(hist_games[["game_id", "tip_utc"]], on="game_id").sort_values("tip_utc")
    same = h.drop_duplicates(["team", "key"], keep="last").set_index(["team", "key"])["espn_player_id"]
    anyt = h.drop_duplicates("key", keep="last").set_index("key")["espn_player_id"]
    have = set(zip(roster["team"], roster["player_name"].fillna("").map(norm_name)))
    ids = set(zip(roster["team"], roster["espn_player_id"]))
    add = []
    for r in rows:
        tri, key = FULLNAME_TO_TRICODE.get(r.team), _flip(r.player)
        if tri is None or tri not in set(roster["team"]) or (tri, key) in have:
            continue
        e = same.get((tri, key), anyt.get(key))
        if e is None or (tri, str(e)) in ids:
            continue
        add.append({"team": tri, "espn_player_id": str(e), "player_name": r.player.split(",")[-1].strip() + " "
                    + r.player.split(",")[0].strip(), "position": None, "jersey": None, "espn_injury_status": None,
                    "espn_injury_date": pd.NaT, "source": "replay_report", "fetched_at_utc": dt.datetime.now(dt.timezone.utc)})
        ids.add((tri, str(e)))
    return pd.concat([roster, pd.DataFrame(add)], ignore_index=True) if add else roster


# ------------------------------------------------------------------ injuries
def latest_report(asof_et: dt.datetime, earliest_et: dt.datetime) -> tuple[list[ir.InjuryRow], str | None]:
    """Most recent official report slot at or before asof (stops at earliest). Missing slots are 403."""
    step = ir.slot_minutes(asof_et.date())
    t = asof_et.replace(second=0, microsecond=0)
    t -= dt.timedelta(minutes=t.minute % step)
    while t >= earliest_et:
        url = ir.report_url(t)
        try:
            pdf = ir.fetch_pdf(url)
        except requests.RequestException:
            pdf = None
        if pdf:
            rows = ir.parse_pdf(pdf)
            ts = rows[0].report_ts if rows else None
            if ts is None or dt.datetime.fromisoformat(ts) <= asof_et.replace(tzinfo=None):
                return rows, url
        t -= dt.timedelta(minutes=ir.slot_minutes(t.date()))
    return [], None


def _same_first(a: str, b: str) -> bool:
    """Jalen vs Jaylin, LeBron vs Bronny -> different; Nic vs Nicolas -> same."""
    return a.startswith(b) or b.startswith(a)


def _flip(name: str) -> str:
    last, _, first = name.partition(",")
    return norm_name(f"{first.strip()} {last.strip()}")


def injury_status(roster: pd.DataFrame, target_date: dt.date, asof_utc: dt.datetime, live: bool,
                  report: tuple[list[ir.InjuryRow], str | None]) -> tuple[pd.DataFrame, pd.DataFrame]:
    """Adds injury_status / injury_source / injury_report_ts / p_play to the roster.

    Official report first (last report <= asof). Teams the report does not cover (no report yet, or
    NOT YET SUBMITTED) fall back to ESPN roster flags dated <= asof (live only). Returns (roster, report rows).
    """
    rows, url = report
    rep = pd.DataFrame([r.__dict__ for r in rows if r.game_date == target_date.isoformat()])
    covered: set[str] = set()
    if len(rep):
        rep["team"] = rep["team"].map(FULLNAME_TO_TRICODE)
        covered = set(rep.loc[rep["status"] != "NOT_YET_SUBMITTED", "team"].dropna())
        rep = rep[rep["status"] != "NOT_YET_SUBMITTED"].copy()
        rep["key"] = rep["player"].map(_flip)
    r = roster.copy()
    r["key"] = r["player_name"].fillna("").map(norm_name)
    r["last"] = r["key"].str.split().str[-1]
    r["injury_status"], r["injury_source"], r["injury_report_ts"], r["injury_reason"] = None, "none", None, None
    rep_rows = []
    if len(rep):
        rep["espn_player_id"] = None
        for i, x in rep.iterrows():
            m = r[(r["team"] == x["team"]) & (r["key"] == x["key"])]
            if m.empty:  # unique last name on the team AND a compatible first name (Nic ~ Nicolas)
                first = x["key"].split()[0]
                cand = r[(r["team"] == x["team"]) & (r["last"] == x["key"].split()[-1])]
                cand = cand[cand["key"].map(lambda k: _same_first(k.split()[0], first))]
                m = cand if len(cand) == 1 else m
            if len(m):
                j = m.index[0]
                r.loc[j, ["injury_status", "injury_source", "injury_report_ts", "injury_reason"]] = \
                    [x["status"], "official_report", x["report_ts"], x["reason"]]
                rep.loc[i, "espn_player_id"] = r.loc[j, "espn_player_id"]
        rep_rows = rep
    if live:
        fb = (~r["team"].isin(covered) & r["espn_injury_status"].notna()
              & (r["espn_injury_date"].isna() | (r["espn_injury_date"] <= pd.Timestamp(asof_utc))))
        r.loc[fb, "injury_status"] = r.loc[fb, "espn_injury_status"].map(ESPN_STATUS).fillna("Questionable")
        r.loc[fb, "injury_source"] = "espn_roster"
    r["p_play"] = r["injury_status"].map(P_PLAY).fillna(1.0)
    out_rep = pd.DataFrame()
    if len(rep_rows):
        out_rep = rep_rows.rename(columns={"player": "player_name"})[
            ["report_ts", "game_date", "team", "player_name", "matchup", "status", "reason", "espn_player_id"]]
        out_rep = out_rep.dropna(subset=["team", "player_name"]).assign(report_url=url)
    return r.drop(columns=["key", "last"]), out_rep


# ------------------------------------------------------------------ spreads / totals
def line_snapshots(games: list[dict], live: bool, get_summary) -> pd.DataFrame:
    """One spread/total row per game. Live: fetched now (timestamped snapshot). Replay: ESPN pregame
    line from the stored summary, untimestamped (probably closing): flagged is_historical_closing."""
    rows = []
    now = dt.datetime.now(dt.timezone.utc).isoformat(timespec="seconds")
    for g in games:
        try:
            summ = get_summary(g["espn_game_id"])
            ln = espn.pregame_line(g["espn_game_id"], summ)
        except requests.RequestException as e:
            log.warning("no line for %s: %s", g["espn_game_id"], e)
            continue
        rec = tables.line_record({"game_id": g["espn_game_id"], "home": g["home"], "away": g["away"]}, ln, now)
        if rec:
            if live:
                rec["source"] = f"{rec['source']}_live"
            rec["is_historical_closing"] = not live
            rows.append(rec)
    return pd.DataFrame(rows)
