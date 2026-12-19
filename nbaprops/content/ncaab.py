"""College basketball (NCAAM) marketing posts (2026-11-21, user): 1-2 value plays a day on a logo card for X / Threads /
Instagram (Buffer), and 1-4 plays for the r/sportsbook daily NCAAB thread (Reddit comment on the Content page).

Picks come from the members' NCAAB board (v_ncaab_board, sql/050: same rule as the paper log on the current median line).
Automatic screens (the qualitative checks that can be coded; research 2026-11-21):
  * the market moved AGAINST our side by >= 1.5 points since PropLine's first stored line -> skip (news we can't see;
    11/21 San Diego/UC Irvine total fell 10 points overnight with no story we could find),
  * spreads of 20+ points -> only at EV >= 5%, and at most ONE per post (2026-12-12, user: "whatever the math says".
    Paper spreads 11/19-12/12: 20+ = 59-55, -1.8% ROI but +1.2 pts CLV (76% beat), vs +0.4-0.8 for smaller spreads;
    final margins are no noisier (sd ~10 either way); 20+ at EV >= 5% = 28-24, +5.4u; under 5% = -12%. Was: always skip.)
  * fewer than 5 books, or tip within 90 minutes -> skip.
  * totals -> skip (2026-11-28, user: totals have done badly in the posts and the model picks; spreads only for now;
    rollback: TOTALS_ON = True).
A picks file (scripts/content.py ncaab --picks-file) overrides the choice and the write-ups for hand-researched days.
No record or ROI in any post: the NCAAB model is paper-tracked only (CLAUDE.md).
"""
from __future__ import annotations

import base64
import datetime as dt
import os
import statistics

import requests

from nbaprops import db
from .cards import BOOK, _e, _logo_uri, fmt_price, page, tip_et

LOGO_URL = "https://a.espncdn.com/i/teamlogos/ncaa/500/{}.png"
MOVE_AGAINST = 1.5
MAX_SPREAD = 20          # a "big" spread: allowed only at BIG_SPREAD_EV, at most one per post (keep_one_big)
BIG_SPREAD_EV = 0.05
MIN_BOOKS = 5
BOOK.setdefault("thescorebet", "theScore Bet"); BOOK.setdefault("betonlineag", "BetOnline"); BOOK.setdefault("bovada", "Bovada")
BOOK.setdefault("kalshi", "Kalshi"); BOOK.setdefault("polymarket", "Polymarket")
X_TAGS = "#CollegeBasketball #CBB #MarchMadness"
IG_TAGS = "#CollegeBasketball #CBB #NCAAB #SportsBetting #MarchMadness"


def _rest(table: str, params: dict) -> list[dict]:
    """Plain PostgREST read (db.select's range paging 416s on some small reads)."""
    base, headers = db._cfg()
    r = requests.get(f"{base}/rest/v1/{table}", headers=headers, params=params, timeout=60)
    r.raise_for_status()
    return r.json()


def _num(x):
    return None if x is None or x != x else float(x)


def school(team_id: str, fallback: str, names: dict) -> str:
    return names.get(str(team_id)) or fallback


def candidates(day: dt.date, now: dt.datetime | None = None) -> list[dict]:
    """Every value play on the board for `day`, as pick dicts (screens applied in `screen`)."""
    now = now or dt.datetime.now(dt.timezone.utc)
    rows = _rest("v_ncaab_board", {"game_date": f"eq.{day}"})
    ids = sorted({str(r[c]) for r in rows for c in ("home_id", "away_id")})
    names = {t["espn_team_id"]: t["location"] for t in _rest("ncaab_teams", {"espn_team_id": f"in.({','.join(ids)})", "select": "espn_team_id,location"})} if ids else {}
    evs = _rest("ncaab_events", {"game_id": f"in.({','.join(str(r['game_id']) for r in rows)})", "select": "propline_event_id,game_id"}) if rows else []
    ev_of = {str(e["game_id"]): e["propline_event_id"] for e in evs}
    # teams still playing the night before (back-to-back tournament days): their numbers miss tonight's game (sql/065)
    busy = {str(g[c]) for g in _rest("ncaab_games", {"game_date": f"eq.{day - dt.timedelta(days=1)}", "select": "home_id,away_id,status"})
            if g["status"] not in ("STATUS_FINAL", "STATUS_POSTPONED", "STATUS_CANCELED") for c in ("home_id", "away_id")}
    out = []
    for r in rows:
        tip = dt.datetime.fromisoformat(str(r["tip_utc"]).replace("Z", "+00:00"))
        home = {"id": str(r["home_id"]), "name": school(r["home_id"], r["home_name"], names), "abbr": r["home_abbr"]}
        away = {"id": str(r["away_id"]), "name": school(r["away_id"], r["away_name"], names), "abbr": r["away_abbr"]}
        base = {"game_id": str(r["game_id"]), "tip_utc": r["tip_utc"], "tip": tip, "home": home, "away": away,
                "neutral": bool(r.get("neutral_site")), "books": int(r.get("books") or 0), "event": ev_of.get(str(r["game_id"])),
                "playing_tonight": bool({home["id"], away["id"]} & busy),
                "minutes_to_tip": (tip - now).total_seconds() / 60}
        if r.get("spread_value") in ("home", "away"):
            side = r["spread_value"]; team = home if side == "home" else away
            line = _num(r["spread_value_line"]); ms = _num(r["model_spread"])
            model_side = ms if side == "home" else -ms           # model spread for the team we pick (negative = favored)
            out.append({**base, "market": "spread", "side": side, "team": team, "line": line, "book": r["spread_value_book"],
                        "price": _num(r["spread_value_price"]), "ev": _num(r["spread_ev"]), "model_line": model_side,
                        "edge": line - model_side, "label": f"{team['name']} {'PK' if line == 0 else f'{line:+g}'}"})
        if r.get("total_value") in ("over", "under"):
            side = r["total_value"]; line = _num(r["total_value_line"]); mt = _num(r["model_total"])
            out.append({**base, "market": "total", "side": side, "team": None, "line": line, "book": r["total_value_book"],
                        "price": _num(r["total_value_price"]), "ev": _num(r["total_ev"]), "model_line": mt,
                        "edge": (mt - line) if side == "over" else (line - mt), "label": f"{side.title()} {line:g}"})
    for c in out:
        c["move"] = line_move(c)
    return sorted(out, key=lambda c: -(c["ev"] or 0))


def line_move(c: dict) -> float | None:
    """Points the market moved toward our side since PropLine's first stored line (median of books; + = our way)."""
    if not c.get("event"):
        return None
    rows = _rest("ncaab_lines", {"propline_event_id": f"eq.{c['event']}", "market": f"eq.{c['market']}", "select": "book,line,fetched_at", "order": "fetched_at"})
    rows = [r for r in rows if r.get("line") is not None and r["book"] not in ("kalshi", "polymarket")]
    if not rows:
        return None
    first, last = {}, {}
    for r in rows:
        first.setdefault(r["book"], r["line"]); last[r["book"]] = r["line"]
    o, n = statistics.median(first.values()), statistics.median(last.values())
    if c["market"] == "total":
        return (n - o) if c["side"] == "over" else (o - n)    # over: a falling total is against us
    d = n - o                                                 # line = HOME spread
    return -d if c["side"] == "home" else d                   # home pick: home spread getting shorter (more negative) = our way


TOTALS_ON = False   # posts only: the board, paper log and site still show totals


def screen(c: dict) -> str | None:
    if c["market"] == "total" and not TOTALS_ON:
        return "totals are paused in posts for now (spreads only)"
    if c.get("playing_tonight"):
        return "a team is still playing tonight (its result isn't in our numbers yet)"
    if c["books"] < MIN_BOOKS:
        return f"only {c['books']} books"
    if c["minutes_to_tip"] < 90:
        return "tips within 90 minutes"
    if is_big(c) and (c["ev"] or 0) < BIG_SPREAD_EV:
        return f"{abs(c['line']):g}-point spread under {BIG_SPREAD_EV:.0%} EV (20+ spreads need {BIG_SPREAD_EV:.0%}+, max one per post)"
    if c["move"] is not None and c["move"] <= -MOVE_AGAINST:
        return f"market moved {-c['move']:.1f} pts against us since the open"
    return None


def is_big(c: dict) -> bool:
    return c["market"] == "spread" and c.get("line") is not None and abs(c["line"]) >= MAX_SPREAD


def keep_one_big(picks: list[dict]) -> list[dict]:
    """At most one 20+ point spread per post: the first one in the list's order (callers pass best first)."""
    out, big = [], False
    for c in picks:
        if is_big(c):
            if big:
                print(f"ncaab: {c['label']} dropped (one 20+ point spread per post)")
                continue
            big = True
        out.append(c)
    return out


def auto_note(c: dict) -> str:
    """Plain write-up from the numbers (automatic days)."""
    mv = c["move"]
    move = ("The line has moved our way since it opened." if mv is not None and mv >= 0.5 else
            "The market hasn't moved much off its opening number." if mv is not None else "")
    if c["market"] == "spread":
        t = c["team"]["name"]
        ours = f"{t} by {-c['model_line']:.1f}" if c["model_line"] < 0 else f"{t} to lose by {c['model_line']:.1f}" if c["model_line"] > 0 else "a coin flip"
        return f"Our model makes it {ours}, against a line of {c['line']:+g}. {move}".strip()
    return f"Our model projects {c['model_line']:.0f} total points, against a total of {c['line']:g}. {move}".strip()


# ---------------------------------------------------------------- matchup brief (sql/060, the members' game page)
FACTORS = {"efg": ("shooting", "shooting defense"), "tov": ("ball security", "turnover pressure"),
           "orb": ("offensive rebounding", "defensive rebounding"), "ftr": ("getting to the line", "keeping teams off the line"),
           "tpar": ("3-point volume", "running teams off the 3-point line"), "tp": ("3-point shooting", "3-point defense")}
CALLOUT_GAP = 30          # same threshold as the site's style callouts


def _tier(p) -> str | None:
    if p is None:
        return None
    return f"top {max(1, round(100 - p))}%" if p >= 50 else f"bottom {max(1, round(p))}%"


def _team_brief(t: dict) -> dict:
    r, f, rec = t.get("rating") or {}, t.get("factors") or {}, t.get("record") or {}
    style = {}
    for k, (off, dfn) in FACTORS.items():
        o, d = (f.get("off") or {}).get(k), (f.get("def") or {}).get(k)
        style[k] = {"off": o and {"value": o[0], "pctile": o[1], "what": off},
                    "def": d and {"value": d[0], "pctile": d[1], "what": dfn}}
    def g(x):
        site = {"home": "vs", "away": "@", "neutral": "N"}[x["site"]]
        res = "W" if x["pts"] > x["opp_pts"] else "L"
        rank = f"#{x['opp_rank']} " if x.get("opp_rank") and x["opp_rank"] <= 100 else ""
        ats = "" if x.get("spread") is None else f", {x['spread']:+g} {'covered' if x['ats'] == 'W' else 'missed' if x['ats'] == 'L' else 'push'}"
        return f"{x['date'][5:]} {site} {rank}{x.get('opp_abbr') or x.get('opp') or 'non-D1'}: {res} {x['pts']}-{x['opp_pts']}{ats}"
    return {"team": t.get("school") or t.get("name"), "abbr": t.get("abbr"),
            "rank": r.get("net_rank"), "of_teams": r.get("n_teams"), "net": r.get("net"),
            "adj_off": r.get("adj_o"), "off_rank": r.get("o_rank"), "adj_def": r.get("adj_d"), "def_rank": r.get("d_rank"),
            "tempo": r.get("tempo"), "tempo_rank": r.get("t_rank"),
            "net_trend": [p["net"] for p in (t.get("trend") or [])][-7:],
            "ppg": f.get("ppg"), "opp_ppg": f.get("opp_ppg"), "games": f.get("games"),
            "record": rec and f"{rec.get('w', 0)}-{rec.get('l', 0)}",
            "ats": rec and f"{rec.get('ats_w', 0)}-{rec.get('ats_l', 0)}" + (f"-{rec['ats_p']}" if rec.get("ats_p") else ""),
            "splits": {k: f"{v['w']}-{v['l']} (avg margin {v['margin']:+g})" for k, v in (rec.get("splits") or {}).items() if v.get("margin") is not None},
            "last5": [g(x) for x in (t.get("recent") or [])],
            "rest_days": t.get("rest_days"), "travel_miles": t.get("miles"), "style": style}


def _callouts(d: dict) -> list[str]:
    out = []
    for o_side, d_side in (("away", "home"), ("home", "away")):
        o, dd = d.get(o_side) or {}, d.get(d_side) or {}
        fo, fd = (o.get("factors") or {}).get("off") or {}, (dd.get("factors") or {}).get("def") or {}
        for k, (off, dfn) in FACTORS.items():
            if k == "tp" or k not in fo or k not in fd or fo[k][1] is None or fd[k][1] is None:
                continue                                   # 3P% is mostly noise: never a callout (site does the same)
            gap = fo[k][1] - fd[k][1]
            if abs(gap) >= CALLOUT_GAP:
                edge = o if gap > 0 else dd
                out.append((abs(gap), f"Edge {edge.get('school') or edge.get('abbr')}: {o.get('school')}'s {off} ({_tier(fo[k][1])}) "
                                      f"vs {dd.get('school')}'s {dfn} ({_tier(fd[k][1])})"))
    return [t for _, t in sorted(out, reverse=True)[:3]]


def brief(detail: dict | None) -> dict | None:
    """The game page's numbers, compact, for the morning agent (and the automatic notes). Our numbers only: ranks,
    ratings, style percentiles, records / ATS vs ESPN's DraftKings close, rest, travel, past meetings."""
    if not detail:
        return None
    c = detail.get("call") or {}
    home, away = detail.get("home") or {}, detail.get("away") or {}
    names = {home.get("id"): home.get("abbr") or home.get("school"), away.get("id"): away.get("abbr") or away.get("school")}
    h2h = [f"{m['date']}: {names.get(m['home_id'], '?')} {m['home_score']}-{m['away_score']} {names.get(m['away_id'], '?')}"
           f"{' (neutral)' if m.get('neutral') else ''}" for m in (detail.get("h2h") or [])[:5]]
    return {"projected_score": c and f"{away.get('abbr')} {c.get('proj_away')} - {home.get('abbr')} {c.get('proj_home')}",
            "home_win_chance": c.get("home_win_p"), "away": _team_brief(away), "home": _team_brief(home),
            "style_callouts": _callouts(detail), "past_meetings": h2h,
            "venue": (detail.get("game") or {}).get("venue"), "conference_game": (detail.get("game") or {}).get("conference_game")}


BRIEF_WAITS = (5, 15, 30)   # seconds before each retry


def game_briefs(game_ids) -> dict[str, dict | None]:
    """matchup_data per game. ncaab_game_detail rescans the season's box scores, and at ~9:30 PM ET (live games, odds
    pulls) it hit the API statement timeout for 2-12 games a night from 2026-12-15: those picks reached the agent with
    no ratings / style numbers and the write-ups went thin (user 2026-12-19). So: retry with waits, log the reason."""
    import time
    out, stop = {}, time.monotonic() + 8 * 60          # retries stop after 8 minutes in all (the agent waits on this)
    for gid in sorted(set(game_ids)):
        out[gid] = None
        for k, wait in enumerate((0, *BRIEF_WAITS)):
            if k and time.monotonic() + wait > stop:
                break
            time.sleep(wait)
            try:
                out[gid] = brief(db.rpc("ncaab_game_detail", p_game_id=gid))
                break
            except Exception as e:                   # the brief is extra context; never block the shortlist
                body = getattr(getattr(e, "response", None), "text", "") or ""
                print(f"ncaab brief {gid} (try {k + 1}): {e} {body[:200]}")
    missing = [g for g, v in out.items() if v is None]
    if missing:
        print(f"::warning::ncaab briefs missing for {len(missing)} of {len(out)} games: {', '.join(missing)}")
    return out


def matchup(c: dict) -> str:
    return f"{c['away']['name']} {'vs' if c['neutral'] else '@'} {c['home']['name']}"


# ---------------------------------------------------------------- card
def _logo(team_id: str) -> str:
    try:
        r = requests.get(LOGO_URL.format(team_id), timeout=20)
        if r.ok and r.content[:4] == b"\x89PNG":
            return "data:image/png;base64," + base64.b64encode(r.content).decode()
    except requests.RequestException:
        pass
    return ""


def _team(t: dict, size: int, pick: bool) -> str:
    src = _logo(t["id"])
    ring = "border:3px solid #ADE74E;box-shadow:0 0 34px rgba(173,231,78,.30)" if pick else "border:2px solid #2a343e"
    img = (f'<img src="{src}" style="width:{size * .74:.0f}px;height:{size * .74:.0f}px;object-fit:contain">' if src else
           f'<span style="font-family:\'Barlow Condensed\';font-weight:800;font-size:{size * .3:.0f}px">{_e(t["abbr"])}</span>')
    return (f'<div style="display:flex;flex-direction:column;align-items:center;gap:10px;width:{size + 70}px">'
            f'<div style="width:{size}px;height:{size}px;border-radius:50%;background:#ECEFF2;display:flex;align-items:center;justify-content:center;{ring}">{img}</div>'
            f'<div style="font-family:\'Barlow Condensed\';font-weight:700;font-size:{30 if size > 120 else 25}px;text-transform:uppercase;text-align:center;line-height:1">{_e(t["name"])}</div></div>')


def _pick_block(c: dict, big: bool) -> str:
    size = 150 if big else 108
    pick_home = c["market"] == "spread" and c["side"] == "home"
    pick_away = c["market"] == "spread" and c["side"] == "away"
    when = f'{"Neutral site · " if c["neutral"] else ""}{tip_et(c["tip_utc"])}'
    if c["market"] == "spread":
        ours = c["model_line"]; mk = f'{c["team"]["abbr"]} {c["line"]:+g}'
        ours_txt = f'{c["team"]["abbr"]} {ours:+.1f}'
    else:
        mk = f'{c["line"]:g}'; ours_txt = f'{c["model_line"]:.1f}'
    fs = 66 if big else 54
    note = c.get("card_note") or c.get("note") or ""
    return f"""
<div class="panel" style="padding:{26 if big else 20}px 28px;margin-top:{26 if big else 18}px">
  <div style="display:flex;align-items:center;justify-content:space-between">
    {_team(c["away"], size, pick_away)}
    <div style="text-align:center"><div class="mono muted" style="font-size:{34 if big else 28}px">{"VS" if c["neutral"] else "@"}</div>
      <div class="muted" style="font-size:20px;font-weight:600;margin-top:8px">{_e(when)}</div></div>
    {_team(c["home"], size, pick_home)}
  </div>
  <div style="margin-top:{22 if big else 16}px;display:flex;align-items:center;justify-content:space-between;background:#ADE74E;color:#090E12;border-radius:16px;padding:{16 if big else 12}px 24px">
    <div style="font-family:'Barlow Condensed';font-weight:800;font-size:{fs}px;line-height:1;text-transform:uppercase">{_e(c["label"])}</div>
    <div style="text-align:right;font-weight:700;font-size:22px;line-height:1.2">{_e(BOOK.get(c["book"], c["book"] or ""))}<br><span class="mono" style="font-size:28px">{fmt_price(c["price"])}</span></div>
  </div>
  <div style="display:grid;grid-template-columns:1fr 1fr 1fr;gap:14px;margin-top:16px">
    <div><div class="label">Our line</div><div class="mono lime" style="font-size:{40 if big else 34}px">{_e(ours_txt)}</div></div>
    <div><div class="label">Market</div><div class="mono" style="font-size:{40 if big else 34}px">{_e(mk)}</div></div>
    <div><div class="label">Edge</div><div class="mono lime" style="font-size:{40 if big else 34}px">{c["edge"]:.1f} pts</div></div>
  </div>
  {f'<div style="margin-top:14px;font-size:{23 if big else 21}px;line-height:1.35;color:#C5CCD3"><span class="lime" style="font-weight:700">Why: </span>{_e(note)}</div>' if note else ""}
</div>"""


def card(picks: list[dict], day_label: str) -> str:
    big = len(picks) == 1
    title = "College hoops value" if len(picks) > 1 else "College hoops value play"
    body = f"""
<div class="top"><div class="brand"><img src="{_logo_uri()}"><div class="word">Prop<span>Predictor</span></div></div>
<div style="display:flex;gap:12px"><span class="chip ghost">{_e(day_label)}</span><span class="chip">NCAAM</span></div></div>
<div style="font-family:'Barlow Condensed';font-weight:800;font-size:{80 if big else 68}px;line-height:1;margin-top:{40 if big else 30}px;text-transform:uppercase">{title}</div>
<div class="muted" style="font-size:24px;margin-top:8px;font-weight:600">Our model's number vs the betting market</div>
{"".join(_pick_block(c, big) for c in picks)}
<div class="foot"><div class="url">theproppredictor<span class="lime">.com</span></div>
<div class="fine">Model line, not a guarantee.<br>21+ · Gamble responsibly · 1-800-GAMBLER</div></div>"""
    return page(body)


# ---------------------------------------------------------------- captions
def _line(c: dict) -> str:
    return f"{c['label']} ({fmt_price(c['price'])}, {BOOK.get(c['book'], c['book'])})"


def x_text(picks: list[dict]) -> str:
    rows = []
    for c in picks:
        if c["market"] == "spread":
            ours = f"{c['team']['abbr']} by {-c['model_line']:.1f}" if c["model_line"] < 0 else f"{c['team']['abbr']} +{c['model_line']:.1f}"
        else:
            ours = f"{c['model_line']:.0f} points"
        rows.append(f"{_line(c)}\n{matchup(c)}, {tip_et(c['tip_utc'])}\nOur number: {ours}")
    head = "College hoops: our model vs the market" if len(picks) > 1 else "College hoops: our model vs the market today"
    t = ""
    for tags in (X_TAGS, "#CollegeBasketball #CBB", "#CollegeBasketball", ""):   # X limit 280
        t = f"{head}\n\n" + "\n\n".join(rows) + (f"\n\n{tags}" if tags else "")
        if len(t) <= 280:
            return t
    return t[:280]


def ig_text(picks: list[dict]) -> str:
    body = "\n\n".join(f"{_line(c)}\n{matchup(c)} · {tip_et(c['tip_utc'])}\n{c.get('note') or auto_note(c)}" for c in picks)
    return f"College hoops value from our model today.\n\n{body}\n\nFull college board for members: link in bio.\n\n{IG_TAGS}"


# Top of every college Reddit comment (user 2026-11-30): two record lines the user fills in by hand before posting.
# Left blank on purpose: the code never writes a college record into a post.
RECORD_HEADER = "Reddit ATS picks:\n\nModel ATS picks:"


def reddit_text(picks: list[dict], intro: str | None = None) -> str:
    intro = intro or ("College plays from our model today. It builds team ratings from this season's results, adjusts for venue and "
                      "rest, and compares its number with the market. We only post the ones that still look right after checking "
                      "the news and how the line has moved.")
    parts = [RECORD_HEADER, intro]
    for c in picks:
        parts.append(f"{_line(c)}\n{matchup(c)}, {tip_et(c['tip_utc'])}\n\n{c.get('reddit') or c.get('note') or auto_note(c)}")
    return "\n\n".join(parts)


# ---------------------------------------------------------------- morning agent (sql/056)
def key(c: dict) -> str:
    return f"{c['game_id']}:{c['market']}"


def shortlist(day: dt.date) -> list[dict]:
    """Today's value plays for the morning agent: numbers, line movement and the automatic screen (null = eligible)."""
    out = []
    cands = candidates(day)
    briefs = game_briefs(c["game_id"] for c in cands)
    for c in cands:
        out.append({"matchup_data": briefs.get(c["game_id"]), "key": key(c), "label": c["label"], "matchup": matchup(c), "tip_utc": c["tip_utc"], "tip_et": tip_et(c["tip_utc"]),
                    "neutral_site": c["neutral"], "home": c["home"]["name"], "away": c["away"]["name"], "market": c["market"],
                    "side": c["side"], "team": c["team"]["name"] if c["team"] else None, "line": c["line"], "book": c["book"],
                    "price": c["price"], "ev": round(c["ev"] or 0, 4), "model_line": round(c["model_line"], 1), "edge_pts": round(c["edge"], 1),
                    "move_since_open": None if c["move"] is None else round(c["move"], 2), "books": c["books"],
                    "screen": screen(c), "auto_note": auto_note(c)})
    return out


def store_shortlist(day: dt.date) -> int:
    """Upsert the candidates (an existing agent selection is kept)."""
    import pandas as pd
    rows = shortlist(day)
    if not rows:
        return 0
    db.upsert("content_ncaab_shortlists", pd.DataFrame([{"post_date": str(day), "candidates": rows,
                                                          "created_at": dt.datetime.now(dt.timezone.utc).isoformat()}]), "post_date")
    return len(rows)


def selection(day: dt.date) -> dict | None:
    rows = _rest("content_ncaab_shortlists", {"post_date": f"eq.{day}", "select": "selection"})
    return rows[0]["selection"] if rows and rows[0].get("selection") is not None else None
