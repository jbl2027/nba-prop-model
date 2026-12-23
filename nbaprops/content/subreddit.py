"""r/PropPredictor posts for the Devvit bot (2026-12-14, user; plan: docs/SUBREDDIT_BOT.md, queue: sql/082 sub_posts).

The user's own r/sportsbook posts (content_posts, Content page) are NOT touched: these are separate, simpler posts for
our own subreddit. Rules (user): write-ups and graphics, NO records (no W-L, units or ROI of our picks, NBA or college),
nothing invented (every number comes from our tables), no hype words (captions.BANNED).

Weekly plan (ET; the bot posts each one when its post_at comes up, checking every 15 minutes):
  every day   Daily Highlights   after the picks run (from 10:30): the day's NBA props + alt parlay + college picks,
                                 cards + write-ups, stickied. CBB-only days: built by the results run, posted 11:30.
  Mon         Power Rankings     results run, 10:00: our college top 25 + the week's biggest movers
  Tue Thu Sat Alt-Line Outliers  picks run: the biggest +EV alternate lines this morning (Parlay Pieces)
  Wed Fri     Minutes Watch      picks run: players projected for far more minutes than usual tonight, and why
  Sat         Best College Games results run, 10:30: today's best matchups with our projected scores
  Sun         Weekly Discussion  results run, 10:00: text-only thread

Blocks (what the Devvit app turns into Reddit rich text): {"t": "h", "text"}, {"t": "p", "text"} (supports **bold** and
[label](url)), {"t": "img", "url", "caption"?}, {"t": "list", "items": [...], "ordered"?}, {"t": "hr"},
{"t": "table", "head": [...], "rows": [[...]]}.
"""
from __future__ import annotations

import base64
import datetime as dt
import math
import os
import re
import secrets
import tempfile
import urllib.request
from pathlib import Path
from zoneinfo import ZoneInfo

import pandas as pd

from nbaprops import db

from . import buffer, captions, cards, sub_cards

ET = ZoneInfo("America/New_York")
SITE = "https://theproppredictor.com"
SUB = "PropPredictor"
FLAIR = {"daily": "Daily Highlights", "rankings": "CBB Rankings", "pieces": "Alt-Line Outliers",
         "roles": "Minutes Watch", "cbb_games": "College Hoops", "discussion": "Discussion"}
WEEKDAY_KINDS = {0: ["rankings"], 1: ["pieces"], 2: ["roles"], 3: ["pieces"], 4: ["roles"], 5: ["pieces", "cbb_games"],
                 6: ["discussion"]}
STAT = {"pts": "Points", "reb": "Rebounds", "ast": "Assists", "fg3m": "3-Pointers", "stl": "Steals", "blk": "Blocks",
        "tov": "Turnovers", "pra": "Pts + Reb + Ast", "pr": "Pts + Reb", "pa": "Pts + Ast", "ra": "Reb + Ast"}
STAT_SHORT = {"pts": "PTS", "reb": "REB", "ast": "AST", "fg3m": "3PM", "stl": "STL", "blk": "BLK", "tov": "TOV",
              "pra": "PRA", "pr": "P+R", "pa": "P+A", "ra": "R+A"}
# our own picks' results never go in these posts (user 2026-12-14: "keeping it simple without any records")
NO_RECORD = re.compile(r"(?i)(\brecord\b\s*:|\b\d+\s*-\s*\d+\s*(?:-\s*\d+\s*)?(?:run|on the season|this season|ats)\b|"
                       r"[+-]\d+(?:\.\d+)?\s*u\b|\bunits?\b|\broi\b|\bhit rate\b)")
CBB_SD = 11.0            # spread of college final margins around our number (bracket.ts uses 11.03 on ratings margins)


# ---------------------------------------------------------------- helpers
def day_label(day: dt.date) -> str:
    return f"{day:%a}, {day:%b} {day.day}"


def et_at(day: dt.date, t: dt.time) -> dt.datetime:
    return dt.datetime.combine(day, t, ET)


def soon(day: dt.date, t: dt.time, minutes: int = 5) -> dt.datetime:
    """t on day, or a few minutes from now if that has passed."""
    return max(et_at(day, t), dt.datetime.now(ET) + dt.timedelta(minutes=minutes))


# the college write-ups (the agent's r/sportsbook text) argue both sides; the sub posts keep only the case for the play
# (user 2026-12-14). A "case against" stretch runs from its opening sentence until the price / line-shopping sentence.
AGAINST = re.compile(r"(?i)\b(case against|against it\b|argument against|the risk\b|the worry|the concern|downside|"
                     r"on the other hand|would make it a pass|what could go wrong|the knock on)")
PRICE_LINE = re.compile(r"(?i)([+-]\d+(?:\.\d+)?\s+at\s+[+-]\d{3}|\b(draftkings|fanduel|betmgm|caesars|fanatics|bovada|"
                        r"betonline|betrivers|hard rock|espn bet|pinnacle|mybookie|lowvig)\b|\bbest price\b)")
# first person singular -> we (user 2026-12-14: the sub speaks as "we")
WE = [(r"\bI am\b", "we are"), (r"\bI was\b", "we were"), (r"\bI'm\b", "we're"), (r"\bI'd\b", "we'd"),
      (r"\bI've\b", "we've"), (r"\bI'll\b", "we'll"), (r"\bI\b", "we"), (r"\bmyself\b", "ourselves"), (r"\bmy\b", "our"),
      (r"\bMy\b", "Our"), (r"\bme\b", "us")]


def we_voice(s: str) -> str:
    for pat, rep in WE:
        s = re.sub(pat, rep, s)
    return re.sub(r"(^|[.!?]\s+)we\b", lambda m: m.group(1) + "We", s)


def clean(text: str | None, drop_against: bool = False) -> str:
    """Drop sentences that carry a pick record / units / ROI, and anything with a hype word; write as "we".
    drop_against: also leave out the case against the play (college write-ups)."""
    if not text:
        return ""
    out, skipping = [], False
    for s in re.split(r"(?<=[.!?])\s+", str(text).replace("—", ", ").strip()):
        low = s.lower()
        if NO_RECORD.search(s) or any(re.search(rf"\b{re.escape(b)}\b", low) for b in captions.BANNED):
            continue
        if drop_against:
            if AGAINST.search(s):
                skipping = True
                continue
            if skipping and not PRICE_LINE.search(s):
                continue
            skipping = False
        out.append(we_voice(s))
    return " ".join(out).strip()


def public_png(day: dt.date, png: bytes) -> str:
    """Public copy the Devvit app can fetch for Reddit's media upload (bucket content-x; cleaned after 30 days)."""
    path = f"{day}/sub-{secrets.token_urlsafe(12)}.png"
    db.storage_put(buffer.PUBLIC_BUCKET, path, png, "image/png")
    return f"{os.environ['SUPABASE_URL'].strip().rstrip('/')}/storage/v1/object/public/{buffer.PUBLIC_BUCKET}/{path}"


def private_png(path: str) -> bytes | None:
    try:
        return db.storage_get(buffer.PRIVATE_BUCKET, path)
    except Exception:                            # noqa: BLE001
        return None


def render(html_doc: str) -> bytes:
    with tempfile.TemporaryDirectory() as d:
        return cards.render(html_doc, Path(d) / "card.png").read_bytes()


def existing(day: dt.date, kind: str) -> dict | None:
    r = db.select("sub_posts", "id,status,blocks", {"post_date": f"eq.{day}", "kind": f"eq.{kind}"})
    return r.to_dict("records")[0] if len(r) else None


def queue(day: dt.date, kind: str, title: str, blocks: list[dict], post_at: dt.datetime, *, sticky: bool = False,
          status: str = "queued", local: Path | None = None) -> bool:
    """Store (or rebuild) one post. A post the bot already took (posting / posted) is never changed."""
    if local is not None:                        # preview only
        local.mkdir(parents=True, exist_ok=True)
        (local / f"{kind}.md").write_text(preview_md(title, blocks, post_at), encoding="utf-8")
        print(f"preview: {local / (kind + '.md')}")
        return True
    old = existing(day, kind)
    if old and old["status"] in ("posting", "posted"):
        print(f"r/{SUB} {kind} {day}: already {old['status']}, unchanged")
        return False
    row = {"post_date": str(day), "kind": kind, "title": title[:300], "flair": FLAIR.get(kind), "blocks": blocks,
           "sticky": sticky, "post_at": post_at.astimezone(dt.timezone.utc).isoformat(), "status": status,
           "attempts": 0, "error": None, "updated_at": dt.datetime.now(dt.timezone.utc).isoformat()}
    imgs = data_urls(blocks)
    if imgs:                                     # sql/087 push carries the graphics (the app fetches nothing)
        row["images"] = imgs
    try:
        db.upsert("sub_posts", pd.DataFrame([row]), "post_date,kind")
    except Exception as e:                       # noqa: BLE001 - sql/087 (images column) not run yet
        if "images" not in row:
            raise
        print(f"r/{SUB} {kind}: stored without images ({e})")
        row.pop("images")
        db.upsert("sub_posts", pd.DataFrame([row]), "post_date,kind")
    print(f"r/{SUB} {kind} {day}: {status} for {post_at.astimezone(ET):%a %H:%M} ET ({title})")
    return True


def data_urls(blocks: list[dict]) -> dict[str, str]:
    """{card url: data URL} for every image block (sql/087: Reddit's media upload takes data URLs, so the pushed post
    needs no fetch domain). An image that can't be read is left out; the app then tries the URL itself."""
    out = {}
    for b in blocks:
        u = b.get("url") if b.get("t") == "img" else None
        if not u or u in out:
            continue
        try:
            with urllib.request.urlopen(u, timeout=30) as r:
                out[u] = "data:image/png;base64," + base64.b64encode(r.read()).decode()
        except Exception as e:                   # noqa: BLE001
            print(f"r/{SUB} image not embedded ({e}): {u}")
    return out


def preview_md(title: str, blocks: list[dict], post_at: dt.datetime) -> str:
    out = [f"# {title}", f"_post at {post_at.astimezone(ET):%a %b %d %H:%M} ET_", ""]
    for b in blocks:
        t = b["t"]
        if t == "h":
            out.append(f"## {b['text']}")
        elif t == "p":
            out.append(b["text"])
        elif t == "img":
            out.append(f"![{b.get('caption') or 'image'}]({b['url']})")
        elif t == "list":
            out += [f"{(str(i) + '.') if b.get('ordered') else '-'} {x}" for i, x in enumerate(b["items"], 1)]
        elif t == "hr":
            out.append("---")
        elif t == "table":
            out += ["| " + " | ".join(b["head"]) + " |", "|" + "---|" * len(b["head"])]
            out += ["| " + " | ".join(str(c) for c in r) + " |" for r in b["rows"]]
        out.append("")
    return "\n".join(out)


def site_line(path: str, text: str) -> dict:
    return {"t": "p", "text": f"{text} [theproppredictor.com]({SITE}{path})"}


def price(p) -> str:
    return cards.fmt_price(p)


def book(b) -> str:
    return cards.BOOK.get(b, b or "")


def num(x, nd: int = 1) -> str:
    return cards.fmt_num(x, nd)


def store_img(day: dt.date, png: bytes | None, local: Path | None, name: str) -> str | None:
    if png is None:
        return None
    if local is not None:
        local.mkdir(parents=True, exist_ok=True)
        (local / name).write_bytes(png)
        return name
    return public_png(day, png)


# ---------------------------------------------------------------- daily highlights (NBA + college)
def stash_cbb(day: dt.date, picks: list[dict], card_png: bytes | None) -> None:
    """scripts/content.py cmd_ncaab: keep the college section (status 'part', never posted on its own), then refresh
    the daily post if it is already queued."""
    from . import ncaab
    if not picks:
        return
    blocks = [{"t": "h", "text": "College basketball"}]
    url = public_png(day, card_png) if card_png else None
    if url:
        blocks.append({"t": "img", "url": url})
    for c in picks:
        why = clean(c.get("reddit") or c.get("note") or ncaab.auto_note(c), drop_against=True)
        blocks.append({"t": "p", "text": f"**{ncaab._line(c)}**\n{ncaab.matchup(c)}, {cards.tip_et(c['tip_utc'])}"
                                         + (f"\n{why}" if why else "")})
    queue(day, "cbb_part", f"college part {day}", blocks, et_at(day, dt.time(12)), status="part")
    old = existing(day, "daily")
    if old and old["status"] == "queued":
        build_daily(day)


def nba_section(day: dt.date, local: Path | None = None) -> list[dict]:
    picks = db.select("content_picks", "*", {"pick_date": f"eq.{day}", "kind": "in.(prop,potd,parlay)"})
    if picks.empty:
        return []
    now = dt.datetime.now(dt.timezone.utc)
    live = pd.to_datetime(picks["tip_utc"], utc=True) > now + dt.timedelta(minutes=30)
    props = picks[live & picks["kind"].isin(["prop", "potd"])]
    legs = picks[picks["kind"] == "parlay"]
    if not live[legs.index].all():               # a parlay with a leg already under way can't be bet: leave it out
        legs = legs.iloc[0:0]
    out: list[dict] = []
    if len(props):
        out.append({"t": "h", "text": "NBA player props"})
        for r in props.to_dict("records"):
            card = private_png(f"{day}/picks-prop-{r['player_key']}-{r['market']}.png".replace(":", "_"))
            url = store_img(day, card, local, f"prop-{r['player_key']}-{r['market']}.png")
            if url:
                out.append({"t": "img", "url": url})
            head = (f"**{r['player_name']} {str(r['side']).capitalize()} {num(r['line'])} {STAT.get(r['market'], r['market'])}**"
                    f" ({price(r['price'])}, {book(r['book'])})")
            why = clean(r.get("note")) or (f"Our projection is {num(r['projection'])} against a line of {num(r['line'])}."
                                           if pd.notna(r.get("projection")) else "")
            out.append({"t": "p", "text": f"{head}\n{why}".strip()})
    if len(legs) >= 2:
        odds = next((re.search(r"[+-]\d+", str(n)).group(0) for n in legs["note"] if re.search(r"[+-]\d+", str(n))), None)
        out.append({"t": "h", "text": "Alt-line parlay"})
        url = store_img(day, private_png(f"{day}/picks-parlay.png"), local, "parlay.png")
        if url:
            out.append({"t": "img", "url": url})
        items = [f"{r['player_name']} {int(float(r['line']) + .5)}+ {STAT.get(r['market'], r['market'])} ({price(r['price'])})"
                 for r in legs.to_dict("records")]
        out.append({"t": "p", "text": f"{len(items)} legs at {book(legs['book'].iloc[0])}" + (f", {odds} total." if odds else ".")
                    + " Each leg is a lower milestone than the main line that the player cleared in most of his last 10 games."})
        out.append({"t": "list", "items": items})
    return out


def build_daily(day: dt.date, local: Path | None = None, cbb_only_at: dt.time | None = None) -> bool:
    nba = nba_section(day, local)
    cbb = existing(day, "cbb_part") if local is None else None
    cbb_blocks = (cbb or {}).get("blocks") or []
    if isinstance(cbb_blocks, str):
        import json
        cbb_blocks = json.loads(cbb_blocks)
    if not nba and not cbb_blocks:
        print(f"r/{SUB} daily {day}: no NBA or college picks")
        return False
    n_nba = sum(1 for b in nba if b["t"] == "p" and b["text"].startswith("**"))
    n_cbb = sum(1 for b in cbb_blocks if b["t"] == "p" and b["text"].startswith("**"))
    bits = ([f"{n_nba} NBA prop{'s' * (n_nba != 1)}"] if n_nba else []) + ([f"{n_cbb} college play{'s' * (n_cbb != 1)}"] if n_cbb else [])
    intro = ("Today's plays from the model, each with the reason it made the cut. We skip anything with an injury or "
             "minutes question still open, and we check how the line has moved since the morning.")
    blocks = [{"t": "p", "text": intro}] + nba + ([{"t": "hr"}] if nba and cbb_blocks else []) + cbb_blocks
    blocks += [{"t": "hr"},
               {"t": "p", "text": "Which one are you on, and what are you fading? Drop your own plays below."},
               site_line("/props", "Full board and the tools behind these:")]
    when = soon(day, cbb_only_at or dt.time(10, 30))
    return queue(day, "daily", f"Daily Highlights · {day_label(day)}: {' + '.join(bits)}", blocks, when,
                 sticky=True, local=local)


# ---------------------------------------------------------------- Monday: college power rankings
def build_rankings(day: dt.date, local: Path | None = None) -> bool:
    r = db.select("v_ncaab_rankings_m", "rank,team_id,team,abbr,adj_o,adj_d,net,wins,losses,rank_7d,as_of")
    if r.empty:
        return False
    r = r.sort_values("rank")
    top = r.head(25)
    def move(x):
        if pd.isna(x["rank_7d"]):
            return {"v": "new", "tone": "muted"}
        d = int(x["rank_7d"]) - int(x["rank"])
        return {"v": f"▲{d}" if d > 0 else f"▼{-d}" if d < 0 else "–", "tone": "up" if d > 0 else "down" if d < 0 else "muted"}
    rows = [[{"v": int(x["rank"]), "tone": "accent" if x["rank"] == 1 else None}, x["team"],
             f"{int(x['wins'])}-{int(x['losses'])}", f"{x['net']:+.1f}", move(x)] for x in top.to_dict("records")]
    spec = {"kicker": "College power rankings", "title": "Our top 25 this week",
            "cols": [{"label": "#", "w": "70px"}, {"label": "Team"}, {"label": "W-L", "align": "r", "w": "110px"},
                     {"label": "Net", "align": "r", "w": "120px"}, {"label": "7 days", "align": "r", "w": "120px"}],
            "rows": rows}
    lab = day_label(day)
    url = store_img(day, render(sub_cards.table_card(spec, lab)), local, "rankings.png")
    t100 = r[(r["rank"] <= 100) & r["rank_7d"].notna()].copy()
    t100["d"] = t100["rank_7d"] - t100["rank"]
    up, down = t100.sort_values("d", ascending=False).head(5), t100.sort_values("d").head(5)
    mv_rows = ([[x["team"], {"v": f"{int(x['rank_7d'])} → {int(x['rank'])}"}, {"v": f"▲{int(x['d'])}", "tone": "up"}]
                for x in up.to_dict("records") if x["d"] > 0]
               + [[x["team"], {"v": f"{int(x['rank_7d'])} → {int(x['rank'])}"}, {"v": f"▼{int(-x['d'])}", "tone": "down"}]
                  for x in down.to_dict("records") if x["d"] < 0])
    mv_url = None
    if mv_rows:
        mv = {"kicker": "Top 100 · last 7 days", "title": "Biggest movers",
              "cols": [{"label": "Team"}, {"label": "Rank", "align": "r", "w": "200px"}, {"label": "Move", "align": "r", "w": "130px"}],
              "rows": mv_rows}
        mv_url = store_img(day, render(sub_cards.table_card(mv, lab)), local, "movers.png")
    t1, t2, t3 = top.iloc[0], top.iloc[1], top.iloc[2]
    gap = float(t1["net"]) - float(t2["net"])
    blocks = [{"t": "p", "text": ("Our weekly college basketball power rankings. Each team gets an offense and a defense rating "
                                  "(points per 100 possessions against an average D-I opponent), adjusted for who they played and "
                                  "where. Net is the gap between the two: how many points per 100 possessions better than average.")}]
    if url:
        blocks.append({"t": "img", "url": url})
    blocks.append({"t": "p", "text": (f"**{t1['team']}** stays on top at {t1['net']:+.1f} net, "
                                      + (f"{gap:.1f} points clear of **{t2['team']}**." if gap >= 0.5 else
                                         f"but **{t2['team']}** is right behind ({t2['net']:+.1f}).")
                                      + f" **{t3['team']}** rounds out the top three. Best offense in the top 25: "
                                      f"**{top.loc[top['adj_o'].idxmax(), 'team']}** ({top['adj_o'].max():.1f}). Best defense: "
                                      f"**{top.loc[top['adj_d'].idxmin(), 'team']}** ({top['adj_d'].min():.1f} allowed).")})
    if mv_url:
        blocks.append({"t": "img", "url": mv_url})
    if len(up) and up.iloc[0]["d"] > 0:
        u = up.iloc[0]
        blocks.append({"t": "p", "text": f"Biggest climber in the top 100: **{u['team']}**, up {int(u['d'])} spots to No. {int(u['rank'])}."
                       + (f" Biggest drop: **{down.iloc[0]['team']}**, down {int(-down.iloc[0]['d'])} to No. {int(down.iloc[0]['rank'])}."
                          if len(down) and down.iloc[0]["d"] < 0 else "")})
    blocks += [{"t": "p", "text": "Who's too high or too low? Tell us where the numbers are missing something."},
               site_line("/tools?tool=rankings", "All 365 teams, team pages and scouting reports (free with an account):")]
    return queue(day, "rankings", f"College Basketball Power Rankings · Week of {day:%b} {day.day}", blocks,
                 soon(day, dt.time(10)), local=local)


# ---------------------------------------------------------------- Tue/Thu/Sat: alt-line outliers (Parlay Pieces)
PIECES_MIN_EV, PIECES_PRICE = 0.05, (-400, 250)


def build_pieces(day: dt.date, local: Path | None = None, n: int = 5) -> bool:
    p = db.select("parlay_pieces_store", "player_key,player_name,team,matchup,market,side,line,main_line,best_book,"
                  "best_price,n_books,p,ev,tip_utc", {"game_date": f"eq.{day}"})
    if p.empty:
        print(f"r/{SUB} pieces {day}: no Parlay Pieces rows")
        return False
    when = soon(day, dt.time(11))
    p = p[(p["n_books"] >= 2) & p["best_price"].between(*PIECES_PRICE) & (p["ev"] >= PIECES_MIN_EV)
          & (pd.to_datetime(p["tip_utc"], utc=True) > when + dt.timedelta(minutes=60))]
    p = p[p["line"] != p["main_line"]]                       # alternates only
    if p.empty:
        print(f"r/{SUB} pieces {day}: nothing at EV >= {PIECES_MIN_EV:.0%}")
        return False
    p = p.sort_values("ev", ascending=False).drop_duplicates("player_key")
    p = p[p.groupby("market").cumcount() < 2].head(n)              # variety: at most 2 per stat
    rung = lambda r: f"{str(r['side']).capitalize()} {num(r['line'])} {STAT_SHORT.get(r['market'], r['market'])}"   # noqa: E731
    rows = [[{"v": r["player_name"], "sub": r["matchup"]},
             {"v": f"{str(r['side']).capitalize()} {num(r['line'])}", "sub": STAT.get(r["market"], r["market"])},
             {"v": price(r["best_price"]), "sub": book(r["best_book"])},
             {"v": f"{100 * r['p']:.0f}%"}, {"v": f"+{100 * r['ev']:.0f}%", "tone": "up"}] for r in p.to_dict("records")]
    spec = {"kicker": "Alt lines · this morning", "title": "Biggest +EV alt lines",
            "cols": [{"label": "Player"}, {"label": "Line", "w": "220px"}, {"label": "Best", "align": "r", "w": "150px"},
                     {"label": "Ours", "align": "r", "w": "105px"}, {"label": "EV", "align": "r", "w": "115px"}],
            "rows": rows}
    url = store_img(day, render(sub_cards.table_card(spec, day_label(day))), local, "pieces.png")
    blocks = [{"t": "p", "text": ("Sportsbooks price the main line carefully. The alternate lines further up and down the ladder "
                                  "get less attention, and that's where the biggest gaps between our number and the price show up. "
                                  "These are this morning's biggest ones, one per player, at two or more books.")}]
    if url:
        blocks.append({"t": "img", "url": url})
    for r in p.to_dict("records"):
        imp = 100 / (r["best_price"] + 100) if r["best_price"] > 0 else -r["best_price"] / (100 - r["best_price"])
        blocks.append({"t": "p", "text": (f"**{r['player_name']} {rung(r)}** ({price(r['best_price'])}, {book(r['best_book'])}, "
                                          f"{r['matchup']})\nMain line {num(r['main_line'])}. The price implies {100 * imp:.0f}%; "
                                          f"our model has {100 * r['p']:.0f}%, which works out to about +{100 * r['ev']:.0f}% expected "
                                          f"return per bet.")})
    blocks += [{"t": "p", "text": ("How to read it: EV is the average return over many bets at this price if our chance is right. "
                                   "Big-plus prices swing a lot game to game, so size them small. Lines move fast, so check the price "
                                   "before you bet.")},
               {"t": "p", "text": "Anyone building parlays out of alt ladders? What's your go-to rung?"},
               site_line("/tools?tool=pieces", "The full list updates through the day in Parlay Pieces:")]
    return queue(day, "pieces", f"Alt-Line Outliers · {day_label(day)}: the biggest +EV alternate lines this morning",
                 blocks, when, local=local)


# ---------------------------------------------------------------- Wed/Fri: minutes watch
def season_minutes(team_players: list[str], day: dt.date) -> pd.DataFrame:
    """Average minutes in this season's regular-season games before `day` (played games only), per nba player id."""
    g = db.select("games", "game_id,game_date,season_type", {"game_date": f"gte.{day - dt.timedelta(days=75)}"})
    g = g[(g["season_type"] == "regular") & (g["game_date"] < str(day))]
    ids = [str(x) for x in g["game_id"]]
    keys = [k for k in team_players if str(k).isdigit()]
    parts = []
    for i in range(0, len(keys), 40):
        pg = db.select("player_games", "game_id,nba_player_id,min,pts", {"nba_player_id": f"in.({','.join(keys[i:i + 40])})"})
        parts.append(pg)
    pg = pd.concat(parts) if parts else pd.DataFrame()
    if pg.empty:
        return pd.DataFrame(columns=["player_key", "gp", "smin", "spts"])
    pg = pg[pg["game_id"].astype(str).isin(ids)]
    pg["min"] = pd.to_numeric(pg["min"], errors="coerce")
    pg = pg[pg["min"] > 0]
    out = pg.groupby("nba_player_id").agg(gp=("min", "size"), smin=("min", "mean"), spts=("pts", "mean")).reset_index()
    return out.rename(columns={"nba_player_id": "player_key"}).astype({"player_key": str})


def build_roles(day: dt.date, local: Path | None = None, n: int = 6) -> bool:
    pr = db.select("v_projections_latest", "game_id,matchup,team,tip_utc,player_key,player_name,injury_status,p_play,"
                   "confidence,min,pts", {"game_date": f"eq.{day}"})
    if pr.empty:
        print(f"r/{SUB} roles {day}: no projections")
        return False
    when = soon(day, dt.time(13))
    pr = pr[pd.to_datetime(pr["tip_utc"], utc=True) > when + dt.timedelta(minutes=45)]
    pr["player_key"] = pr["player_key"].astype(str)
    sm = season_minutes(sorted(pr["player_key"].unique()), day)
    m = pr.merge(sm, on="player_key", how="left")
    out_ = m[m["injury_status"].isin(["Out", "Doubtful"]) & (m["smin"] >= 18) & (m["gp"] >= 5)]
    cand = m[(m["p_play"] >= 0.9) & (m["gp"] >= 5) & (m["confidence"] != "low")].copy()
    cand["d"] = cand["min"] - cand["smin"]
    cand = cand[cand["d"] >= 5].sort_values("d", ascending=False).drop_duplicates("player_key").head(n)
    if len(cand) < 2:
        print(f"r/{SUB} roles {day}: fewer than 2 big minute jumps")
        return False
    rows = [[{"v": r["player_name"], "sub": r["matchup"]}, {"v": f"{r['smin']:.1f}"}, {"v": f"{r['min']:.1f}"},
             {"v": f"+{r['d']:.1f}", "tone": "up"}] for r in cand.to_dict("records")]
    spec = {"kicker": "Minutes watch · tonight", "title": "Bigger roles tonight",
            "cols": [{"label": "Player"}, {"label": "Season", "align": "r", "w": "150px"},
                     {"label": "Tonight", "align": "r", "w": "160px"}, {"label": "Change", "align": "r", "w": "150px"}],
            "rows": rows, "note": "Minutes per game this season vs our projection for tonight, if he plays."}
    url = store_img(day, render(sub_cards.table_card(spec, day_label(day))), local, "roles.png")
    blocks = [{"t": "p", "text": ("Minutes drive almost every prop. When a starter sits, his minutes go somewhere, and the lines don't "
                                  "always catch up. These players project for the biggest jump over their usual minutes tonight.")}]
    if url:
        blocks.append({"t": "img", "url": url})
    for r in cand.to_dict("records"):
        mates = out_[(out_["team"] == r["team"]) & (out_["player_key"] != r["player_key"])].sort_values("smin", ascending=False)
        why = (f" {', '.join(f'{x} ({s})' for x, s in zip(mates['player_name'], mates['injury_status'].str.lower()))} on the injury report."
               if len(mates) else "")
        pts = (f" Projected {num(r['pts'])} points (season {num(r['spts'])})." if pd.notna(r.get("spts")) else "")
        blocks.append({"t": "p", "text": f"**{r['player_name']} ({r['team']})**, {r['matchup']}\n"
                                         f"{r['smin']:.1f} min a game this season, {r['min']:.1f} projected tonight.{why}{pts}"})
    blocks += [{"t": "p", "text": ("Projections update at about 10 AM and 5:30 PM ET as injury reports come in, so a late scratch "
                                   "can change these.")},
               {"t": "p", "text": "Who else is getting a bump tonight that we should be watching?"},
               site_line("/player", "Every player's minutes and projections:")]
    return queue(day, "roles", f"Minutes Watch · {day_label(day)}: who's in line for a bigger role tonight", blocks, when,
                 local=local)


# ---------------------------------------------------------------- Saturday: best college games
def build_cbb_games(day: dt.date, local: Path | None = None, n: int = 6) -> bool:
    pred = db.select("ncaab_predictions", "game_id,home_id,away_id,neutral_site,model_margin,model_total,created_utc",
                     {"game_date": f"eq.{day}"})
    if pred.empty:
        print(f"r/{SUB} cbb_games {day}: no predictions")
        return False
    pred = pred.sort_values("created_utc").drop_duplicates("game_id", keep="last")
    g = db.select("ncaab_games", "game_id,tip_utc", {"game_date": f"eq.{day}"})
    pred = pred.merge(g.astype({"game_id": str}), on="game_id", how="left") if len(g) else pred.assign(tip_utc=None)
    rk = db.select("v_ncaab_rankings_m", "rank,team_id,team,wins,losses").astype({"team_id": str})
    rmap = {r["team_id"]: r for r in rk.to_dict("records")}
    ids = sorted({str(x) for x in pred["home_id"]} | {str(x) for x in pred["away_id"]})
    loc = db.select("ncaab_teams", "espn_team_id,location", {"espn_team_id": f"in.({','.join(ids)})"}) if ids else pd.DataFrame()
    short = {str(a): b for a, b in zip(loc.get("espn_team_id", []), loc.get("location", [])) if isinstance(b, str) and b}
    rmap = {k: {**v, "team": short.get(k, v["team"])} for k, v in rmap.items()}       # "Florida State", not "... Seminoles"
    when = soon(day, dt.time(10, 30))
    games = []
    for r in pred.to_dict("records"):
        h, a = rmap.get(str(r["home_id"])), rmap.get(str(r["away_id"]))
        if not h or not a or r.get("tip_utc") is None or pd.isna(r.get("tip_utc")):
            continue
        if local is None and pd.Timestamp(r["tip_utc"]).tz_convert("UTC") < when + dt.timedelta(minutes=30):
            continue
        if max(h["rank"], a["rank"]) > 100:
            continue
        margin, total = float(r["model_margin"]), float(r["model_total"])
        hs, as_ = (total + margin) / 2, (total - margin) / 2
        ph = 0.5 * (1 + math.erf(margin / (CBB_SD * math.sqrt(2))))
        games.append({**r, "h": h, "a": a, "hs": hs, "as": as_, "ph": ph,
                      "score": h["rank"] + a["rank"] + 3 * abs(margin)})
    if len(games) < 3:
        print(f"r/{SUB} cbb_games {day}: fewer than 3 games between top-100 teams")
        return False
    games = sorted(games, key=lambda x: x["score"])[:n]
    games.sort(key=lambda x: x["tip_utc"])
    def nm(t):
        return f"#{int(t['rank'])} {t['team']}"
    rows = []
    for x in games:
        fav = x["h"] if x["ph"] >= 0.5 else x["a"]
        rows.append([{"v": f"{x['a']['team']} {'vs' if x['neutral_site'] else '@'} {x['h']['team']}",
                      "sub": f"#{int(x['a']['rank'])} vs #{int(x['h']['rank'])} · {cards.tip_et(x['tip_utc'])}"},
                     {"v": f"{round(x['as'])}-{round(x['hs'])}"},
                     {"v": f"{100 * max(x['ph'], 1 - x['ph']):.0f}%", "sub": fav["team"][:22], "tone": "up"}])
    spec = {"kicker": "College hoops · today", "title": "Today's best games",
            "cols": [{"label": "Matchup"}, {"label": "Our score", "align": "r", "w": "200px"},
                     {"label": "Win chance", "align": "r", "w": "230px"}],
            "rows": rows, "note": "Away team's score first. Ranks are our power rankings."}
    url = store_img(day, render(sub_cards.table_card(spec, day_label(day))), local, "cbb_games.png")
    blocks = [{"t": "p", "text": ("The best college games on today's board, picked by our power rankings, with our projected score "
                                  "and each favorite's chance to win.")}]
    if url:
        blocks.append({"t": "img", "url": url})
    for x in games:
        fav, dog = (x["h"], x["a"]) if x["ph"] >= 0.5 else (x["a"], x["h"])
        spread = abs(x["hs"] - x["as"])
        pct = f"{100 * max(x['ph'], 1 - x['ph']):.0f}%"
        call = (f"Basically a coin flip: {fav['team']} wins {pct} of the time." if spread < 1.5 else
                f"That's {fav['team']} by {max(1, abs(round(x['hs']) - round(x['as'])))}, winning {pct} of the time.")
        blocks.append({"t": "p", "text": (f"**{nm(x['a'])} {'vs' if x['neutral_site'] else '@'} {nm(x['h'])}**, "
                                          f"{cards.tip_et(x['tip_utc'])}\nOur score: {x['a']['team']} {round(x['as'])}, "
                                          f"{x['h']['team']} {round(x['hs'])}. {call}")})
    blocks += [{"t": "p", "text": "Which one are you watching, and who pulls the upset?"},
               site_line("/college-basketball", "Team pages and the full rankings:")]
    return queue(day, "cbb_games", f"Today's Best College Basketball Games · {day_label(day)} (projected scores)", blocks,
                 when, local=local)


# ---------------------------------------------------------------- Sunday: weekly discussion
def build_discussion(day: dt.date, local: Path | None = None) -> bool:
    nxt = day + dt.timedelta(days=1)
    blocks = [{"t": "p", "text": ("Weekly discussion thread. Talk about anything NBA, college hoops or props: what hit, what "
                                  "didn't, which numbers look off to you, and what you want us to build next.")},
              {"t": "p", "text": "A few prompts to get it going:"},
              {"t": "list", "items": ["Which player's line has been wrong all season, and which way?",
                                      "Best bet you passed on last week?",
                                      "Any tool or post you want to see here every week?"]},
              {"t": "p", "text": "What's coming up here this week:"},
              {"t": "list", "items": [f"Monday {nxt:%b} {nxt.day}: college power rankings",
                                      "Tuesday, Thursday, Saturday: the biggest +EV alternate lines of the morning",
                                      "Wednesday, Friday: minutes watch for players stepping into bigger roles",
                                      "Saturday: the day's best college games with our projected scores",
                                      "Every day: Daily Highlights with the model's NBA and college plays"]}]
    return queue(day, "discussion", f"Weekly Discussion · Week of {nxt:%b} {nxt.day}", blocks, soon(day, dt.time(10)),
                 local=local)


BUILDERS = {"rankings": build_rankings, "pieces": build_pieces, "roles": build_roles, "cbb_games": build_cbb_games,
            "discussion": build_discussion, "daily": build_daily}
MORNING = ("rankings", "cbb_games", "discussion")      # the results run (~8:15 ET): college + text posts
AFTER_PICKS = ("pieces", "roles")                      # the picks run: needs this morning's lines and projections


def _run(day: dt.date, kinds) -> None:
    for k in kinds:
        try:
            BUILDERS[k](day)
        except Exception as e:                   # noqa: BLE001 - one post never blocks another, or the caller
            print(f"r/{SUB} {k} {day} failed: {e}")


def morning(day: dt.date) -> None:
    """Called at the end of the results run."""
    _run(day, [k for k in WEEKDAY_KINDS[day.weekday()] if k in MORNING])
    try:                                         # no NBA slate today: post the college plays on their own
        if db.count("games", game_date=str(day)) == 0 and existing(day, "cbb_part"):
            build_daily(day, cbb_only_at=dt.time(11, 30))
    except Exception as e:                       # noqa: BLE001
        print(f"r/{SUB} daily (college only) {day} failed: {e}")


def after_picks(day: dt.date) -> None:
    """Called at the end of the picks run."""
    _run(day, ["daily"] + [k for k in WEEKDAY_KINDS[day.weekday()] if k in AFTER_PICKS])
