"""Per-platform post text. Plain templates; the morning agent may replace `notes` (the one-line "why") per pick.

Reddit: no links in r/sportsbook (POTD rules) and no hype; X: short, one image; IG: caption + hashtags.
"""
from __future__ import annotations

import datetime as dt
import re

from . import slop
from .cards import BOOK, fmt_num, fmt_price, tip_et

RG = ""          # no 21+ line in post text (user, 2026-10-26); the cards keep it in their footer
TAGS = "#NBA #NBAProps #PlayerProps #NBABets #PrizePicks #Underdog #SportsBetting"


def pick_line(c: dict) -> str:
    book = c.get("sb_book") or c.get("best_book")
    line = c.get("sb_line") if c.get("sb_book") else c.get("best_line")
    price = c.get("sb_price") if c.get("sb_book") else c.get("best_price")
    return (f"{c['player_name']} {c['side'].capitalize()} {fmt_num(line)} {c['stat_label']} "
            f"({fmt_price(price)} {BOOK.get(book, book)})").replace(" ()", "")


def why(c: dict, note: str | None) -> str:
    if note:
        return note
    hits = f"{c['l10_hits']}/{c['l10_n']} {c['side']} in his last {c['l10_n']}" if c.get("l10_n") else "no recent games"
    return (f"Projection {fmt_num(c['projection'])} vs line {fmt_num(c['line'])}. "
            f"Projected {fmt_num(c.get('proj_min'), 0)} min (last 5: {fmt_num(c.get('l5_min'), 0)}). {hits}.")


STAT_FULL = {"pts": "Points", "reb": "Rebounds", "ast": "Assists", "fg3m": "3-Pointers Made", "pra": "Pts + Reb + Ast",
             "pr": "Pts + Reb", "pa": "Pts + Ast", "ra": "Reb + Ast"}
HEADER_KEYS = ("NBA Pick of the Day", "Record:", "Sport:", "Game:", "Pick:", "Odds:")
PARLAY_KEYS = ("NBA Parlay of the Day", "Record:", "Sport:", "Book:", "Odds:", "Leg ")
# the parlay block is Unicode bold (parlay_header); the agent's text never re-lists it, in either spelling


def potd_header(c: dict, record: dict, day_label: str) -> str:
    """The bold info block that opens the POTD Reddit post (built from the recorded pick, never by the agent).
    Lines end in two spaces: a Reddit line break without a blank line."""
    rec = f"{record['wins']}-{record['losses']}" + (f"-{record['pushes']}" if record["pushes"] else "")
    book = c.get("sb_book") or c.get("best_book")
    line = c.get("sb_line") if c.get("sb_book") else c.get("best_line")
    price = c.get("sb_price") if c.get("sb_book") else c.get("best_price")
    rows = [f"**NBA Pick of the Day: {day_label}**",
            f"**Record:** {rec}",                                  # no units on the POTD (user 2026-10-28)
            f"**Sport:** NBA",
            f"**Game:** {c['matchup']}, {tip_et(c['tip_utc'])}",
            f"**Pick:** {c['player_name']} {c['side'].capitalize()} {fmt_num(line if line is not None else c['line'])} "
            f"{STAT_FULL.get(c['market'], c['stat_label'])}",
            f"**Odds:** {fmt_price(price)} ({BOOK.get(book, book)})".replace(" ()", "")]
    return "  \n".join(rows)


def potd(c: dict, record: dict, day_label: str, note: str | None) -> dict:
    rec = f"{record['wins']}-{record['losses']}" + (f"-{record['pushes']}" if record["pushes"] else "")
    reddit = (f"{potd_header(c, record, day_label)}\n\n"
              f"{why(c, note)}\n\n"
              f"- {c.get('season_avg_label') or 'Season avg'}: {fmt_num(c.get('season_avg'))} | "
              f"Last 10 avg: {fmt_num(c.get('l10_avg'))}\n"
              f"- Model projection: {fmt_num(c['projection'])}\n\n"
              f"Every pick tracked and graded, wins and losses. {RG}")
    x = (f"POTD {day_label} 🏀\n\n{pick_line(c)}\n\nProj {fmt_num(c['projection'])} · "
         f"L10 {c['l10_hits']}/{c['l10_n']} {c['side']}\nRecord: {rec}\n\n{RG}")
    return {"reddit_title": f"POTD {day_label}: {c['player_name']} {c['side'].capitalize()} {fmt_num(c.get('sb_line') or c['line'])} "
                            f"{c['stat_label']} | Record {rec}",
            "reddit": reddit, "x": x}


RECORD_OPENERS = ("Season record:", "Overall record:", "Record since", "Record:")


def md(d) -> str:
    """'2026-11-19' -> 'Nov 19'."""
    d = dt.date.fromisoformat(str(d)[:10])
    return f"{d:%b} {d.day}"


def marketing_record(rows: list[dict]) -> dict | None:
    """The record posts and cards may cite (edge rule v2, sql/042-043, user 2026-11-18): the LIVE record (every edge on the
    board, user 2026-11-18) since the upgrade (v_public_summary 'model_live') once it has a graded pick, else the BACKTEST (Nov 8-18 lines, never
    posted at the time; always labelled), else the 'season' row (before the upgrade). Adds kind / label / card_label."""
    by = {r.get("period"): r for r in rows or []}
    live, bt, season = by.get("model_live"), by.get("model_backtest"), by.get("season")
    if live and live.get("picks"):
        return {**live, "kind": "live", "label": f"since our model upgrade on {md(live['from_date'])}",
                "card_label": f"New model · live since {md(live['from_date'])}"}
    if bt and bt.get("picks"):
        rng = f"{md(bt['from_date'])}-{md(bt['to_date'])}"
        start = md(dt.date.fromisoformat(str(bt["to_date"])[:10]) + dt.timedelta(days=1))
        return {**bt, "kind": "backtest", "label": f"backtest on the {rng} lines", "live_start": start,
                "card_label": f"New model · backtest {rng}"}
    if season:
        return {**season, "kind": "season", "label": "this season", "card_label": "Season so far"}
    return None


def props_footer(season: dict | None) -> str | None:
    """Closing paragraph of the daily props Reddit post (user 2026-11-12): the whole model's record, not just these
    picks. `season` = marketing_record(v_public_summary rows): live edges since the upgrade, else the labelled
    backtest, else the season row."""
    if not season or not season.get("picks"):
        return None
    w, l, p = int(season["wins"]), int(season["losses"]), int(season.get("pushes") or 0)
    u, roi = float(season["units"] or 0), season.get("roi")
    sign = lambda x: "+" if x >= 0 else "-"
    # numbers in bold (user 2026-11-14, from the format they posted)
    nums = (f"**{w}-{l}" + (f"-{p}" if p else "") + "**" + f", **{sign(u)}{abs(u):.1f} units**"
            + (f", **{sign(float(roi))}{abs(float(roi)) * 100:.1f}% ROI**" if roi is not None else ""))
    if season.get("kind") == "backtest":
        return (f"These are a handful from a much bigger list. We upgraded the model on {season['live_start']}. Run on "
                f"the lines we had {md(season['from_date'])}-{md(season['to_date'])}, the new model's edges went "
                f"{nums} (a backtest, not picks we posted then). From here every edge gets graded at the price we "
                f"post it at, losses included.")
    when = "Since our model upgrade that's" if season.get("kind") == "live" else "This season that's"
    text = (f"These are a handful from a much bigger list. Every edge the model flags gets graded at the price we "
            f"posted it at, losses included. {when} {nums}")
    beat = season.get("clv_beat")
    return text + (f", and we've beaten the closing line **{round(float(beat) * 100)}%** of the time." if beat is not None else ".")


def props_record_line(overall: dict, last: dict | None, last_label: str = "Last night", salt: int = 0,
                      since: str | None = None) -> str | None:
    """Opening of the daily props post, in the format the user posted (2026-11-14): a bold "Record: W-L" line, a blank
    line, then how the last slate went in a plain sentence with its record and units in bold and a check / cross
    ("Good night yesterday at **3-1.** **(+1.97u)** ✅"). The record line carries units and ROI (units / graded picks,
    pushes count, voids don't; user 2026-11-26): "**Record: 46-31, +7.85u, +10.2% ROI**". No "2-2, a split" style labels (a reader flagged those as
    AI-isms, 2026-10-31). `salt` (the date) rotates the wording. `since` is accepted for callers but not shown."""
    n = overall["wins"] + overall["losses"] + overall["pushes"]
    if not n:
        return None
    wl = lambda r: f"{r['wins']}-{r['losses']}" + (f"-{r['pushes']}" if r["pushes"] else "")
    u_all = float(overall.get("units") or 0)                    # + units and ROI per graded pick (user 2026-11-26)
    sgn = lambda x: "+" if x >= 0 else "-"
    line = (f"**Record: {wl(overall)}, {sgn(u_all)}{abs(u_all):.2f}u, "
            f"{sgn(u_all)}{abs(u_all) / n * 100:.1f}% ROI**")
    if last and last["wins"] + last["losses"] + last["pushes"]:
        w, l = last["wins"], last["losses"]
        r, r_end = f"**{wl(last)}**", f"**{wl(last)}.**"          # mid-sentence / end of sentence
        when = "last night" if last_label == "Last night" else last_label.replace("Last slate (", "on ").rstrip(")")
        yday = "yesterday" if when == "last night" else when
        if l == 0 and w >= 2:
            opts = [f"Swept {when}, **{w} for {w}.**", f"Went {r} {when}."]
        elif w > l:
            opts = [f"Solid day {yday}, went {r_end}", f"Went {r} {when}.", f"Good night {yday} at {r_end}"]
        elif w == l:
            opts = [f"Went {r} {when}.", f"Broke even {when} at {r_end}"]
        else:
            opts = [f"Rough one {yday}, went {r_end}", f"Went {r} {when}."]
        text = opts[salt % len(opts)]
        u = float(last.get("units") or 0)
        if round(u, 2):
            text += f" **({'+' if u > 0 else '-'}{abs(u):.2f}u)** {'✅' if u > 0 else '❌'}"
        line += "\n\n" + text
    return line


def props(cs: list[dict], notes: dict, day_label: str, rec_line: str | None = None) -> dict:
    lines = [f"**{pick_line(c)}**  \n{why(c, notes.get(c['key']))}" for c in cs]      # bold play, the why right under it
    body = "\n\n".join(lines)
    reddit = ((f"{rec_line}\n\n" if rec_line else "")
              + f"Props for {day_label}. I left out anything with an injury or minutes question hanging over it."
              f"\n\n{body}\n\n{RG}")
    x_lines = "\n".join(f"• {pick_line(c)}" for c in cs)
    return {"reddit": reddit,
            "x": f"Model props {day_label} 📊\n\n{x_lines}\n\nEvery pick graded publicly. {RG}",
            "x_thread": [f"{pick_line(c)}\n\nProj {fmt_num(c['projection'])} · L10 avg {fmt_num(c.get('l10_avg'))} · "
                         f"{c['l10_hits']}/{c['l10_n']} {c['side']}" for c in cs]}


def leg_text(x: dict) -> str:
    return f"{x['player_name']} {x['rung']} {STAT_FULL.get(x['market'], x['stat_label'])} ({fmt_price(x['price'])})"


_BOLD = {**{chr(ord("A") + i): chr(0x1D400 + i) for i in range(26)},
         **{chr(ord("a") + i): chr(0x1D41A + i) for i in range(26)},
         **{chr(ord("0") + i): chr(0x1D7CE + i) for i in range(10)}}


def bold(s: str) -> str:
    """Unicode mathematical bold: shows as bold wherever it's pasted (X, a Reddit comment box in any mode)."""
    return "".join(_BOLD.get(ch, ch) for ch in s)


def parlay_header(p: dict, record: dict, day_label: str) -> str:
    """Bold info block that opens the Reddit Parlay of the Day post (built from the recorded legs, never the agent).
    Unicode bold, not **: pasted into a Reddit comment box the ** showed up literally (user, 2026-11-01). Two-space
    line ends = Reddit line breaks in Markdown mode. Record only, no units."""
    rows = [bold(f"NBA Parlay of the Day: {day_label}"),
            f"{bold('Record:')} {record['wins']}-{record['losses']}",
            f"{bold('Sport:')} NBA",
            f"{bold('Book:')} {BOOK.get(p['book'], p['book'])}",
            f"{bold('Odds:')} {fmt_price(p['odds'])} ({len(p['legs'])} legs)"]
    rows += [f"{bold(f'Leg {i}:')} {leg_text(x)}, {x['matchup']}" for i, x in enumerate(p["legs"], 1)]
    return "  \n".join(rows)


def parlay(p: dict, record: dict, day_label: str) -> dict:
    """Template Reddit + X text for the alt-line parlay (the agent's copy.parlay replaces the Reddit write-up)."""
    why = "\n\n".join(
        f"{x['player_name']} {x['rung']} {STAT_FULL.get(x['market'], x['stat_label']).lower()}. Main line is "
        f"{fmt_num(x['main_line'])}, we have him at {fmt_num(x['projection'])}, and he's hit {x['rung']} in "
        f"{x['hits']} of his last {x['n']}." for x in p["legs"])
    reddit = (f"{parlay_header(p, record, day_label)}\n\n"
              f"Took overs the model likes and dropped each one to a lower number.\n\n{why}")
    legs = "\n".join(f"✅ {x['player_name']} {x['rung']} {x['stat_label']}" for x in p["legs"])
    x = (f"Alt line parlay for tonight 🎯\n\n{legs}\n\n{fmt_price(p['odds'])} at {BOOK.get(p['book'], p['book'])}. "
         f"Overs the model likes, taken at lower numbers.")
    return {"reddit": reddit, "x": x}


def results(day_label: str, potd_row: dict | None, rec: dict, pr: dict, site: dict | None,
            season: dict | None = None) -> dict:
    u = lambda x: f"{'+' if x >= 0 else ''}{x:.1f}u"
    r = f"{rec['wins']}-{rec['losses']}" + (f"-{rec['pushes']}" if rec["pushes"] else "")
    p = f"{pr['wins']}-{pr['losses']}" + (f"-{pr['pushes']}" if pr["pushes"] else "")
    head = (f"POTD: {potd_row['player_name']} {potd_row['side'].capitalize()} {fmt_num(potd_row['line'])} "
            f"{potd_row['stat_label']}: {potd_row['result'].upper()} (final {fmt_num(potd_row.get('actual'), 0)})\n"
            if potd_row else "")
    site_line = (f"Morning edges: {site['wins']}-{site['losses']} ({site['hit_rate'] * 100:.1f}%, "
                 f"{u(site['units'])})\n" if site and site.get("picks") else "")
    season_line = (f"Season: {season['wins']}-{season['losses']} ({season['hit_rate'] * 100:.1f}%, {u(season['units'])})\n"
                   if season and season.get("picks") else "")
    rec_line = f"POTD record: {r} ({u(rec['units'])})\n" if rec["wins"] + rec["losses"] + rec["pushes"] else ""
    pr_line = f"Highlighted picks: {p} ({u(pr['units'])})\n" if pr["wins"] + pr["losses"] + pr["pushes"] else ""
    text = f"{head}{rec_line}{pr_line}{site_line}{season_line}"
    return {"x": f"Results {day_label} 🧾\n\n{text}\nWins and losses, all graded. {RG}",
            "instagram": f"Last night's receipts 🧾 {day_label}\n\n{text}\nEvery pick graded in public. Link in bio.\n\n"
                         f"{RG}\n\n{TAGS}",
            "reddit": f"**Results {day_label}**\n\n" + text.replace("\n", "\n\n") + f"\n\n{RG}"}


def weekly(week_label: str, days: list[dict], wk: dict, props: dict, site7: dict | None, alltime: dict,
           show_potd: bool = True, season: dict | None = None) -> dict:
    def u(x):
        return f"{'+' if x >= 0 else ''}{x:.1f}u"

    def wl(r):
        return f"{r['wins']}-{r['losses']}" + (f"-{r['pushes']}" if r["pushes"] else "")

    mark = {"win": "✅", "loss": "❌", "push": "➖", "void": "➖"}
    lines = [f"{d['dow']}: {mark.get(d.get('result'), '·')} {d['pick']}" if d.get("pick") else f"{d['dow']}: no pick"
             for d in days]
    extras = []
    if props["wins"] + props["losses"] + props["pushes"] and show_potd:
        extras.append(f"Highlighted picks: {wl(props)} ({u(props['units'])})")
    if site7 and site7.get("picks"):
        extras.append(f"Morning edges, last 7 days: {site7['wins']}-{site7['losses']} "
                      f"({site7['hit_rate'] * 100:.1f}%, {u(site7['units'])})")
    head = f"POTD this week: {wl(wk)} ({u(wk['units'])}) · all-time {wl(alltime)} ({u(alltime['units'])})"
    title = f"Weekly results {week_label}: POTD {wl(wk)} ({u(wk['units'])})"
    if site7 and site7.get("picks"):
        title += f", every flagged edge {site7['hit_rate'] * 100:.1f}%"
    if not show_potd and site7 and site7.get("clv_props"):
        extras.insert(0, f"Beat the closing line on {site7['clv_beat'] * 100:.1f}% of {site7['clv_props']:,} props")
    if not show_potd and season and season.get("picks"):
        extras.insert(0, f"Season: {season['wins']}-{season['losses']} ({season['hit_rate'] * 100:.1f}%, "
                         f"{u(season['units'])})")
    if not show_potd:                             # POTD stopped 2026-11-01: edges, CLV and the season
        lines = []
        head = extras.pop() if site7 and site7.get("picks") else (extras.pop(0) if extras else f"Week {week_label}")
        title = f"Weekly results {week_label}" + (f": every morning edge {site7['wins']}-{site7['losses']} "
                                                  f"({site7['hit_rate'] * 100:.1f}%)" if site7 and site7.get("picks") else "")
    reddit = (f"**{head}**\n\n" + "\n\n".join(lines) + "".join(f"\n\n{x}" for x in extras)
              + f"\n\nEvery pick was posted before tip and graded automatically, losses included. {RG}")
    x = f"Week {week_label} 🧾\n\n{head}\n" + "".join(f"{e}\n" for e in extras) + f"\nAll graded, losses included. {RG}"
    ig = (f"This week's receipts 🧾 {week_label}\n\n{head}\n\n" + "\n".join(lines) + "".join(f"\n\n{e}" for e in extras)
          + f"\n\nEvery pick graded in public. Link in bio.\n\n{RG}\n\n{TAGS}")
    return {"reddit_title": title, "reddit": reddit, "x": x, "instagram": ig}


# ---------------------------------------------------------------- the agent's own post text
# The morning agent may send copy = {"potd": {"reddit", "x"}, "props": {"reddit", "x", "x_thread": [..]},
# "parlay": {"instagram", "x"}}. Each text replaces the template only if it passes these checks; otherwise the
# template is kept for that post (never a half-checked post).
BANNED = ("lock", "guarantee", "can't lose", "cant lose", "free money", "sure thing", "max bet", "hammer it",
          "bet the house", "easy money", "100%", "rotowire")     # rotowire: after scrub_sources, any left = fallback
X_LIMIT, REDDIT_TITLE_LIMIT, REDDIT_LIMIT, IG_LIMIT = 280, 300, 10_000, 2_200


def x_length(text: str) -> int:
    """X counts most emoji and CJK as 2 characters, links as 23; close enough for a guard."""
    import re
    text = re.sub(r"https?://\S+", "x" * 23, text)
    return sum(2 if ord(ch) > 0x2000 else 1 for ch in text)


def check_copy(text, platform: str) -> str | None:
    """Reason the text can't be used, or None."""
    import re
    if not isinstance(text, str) or not text.strip():
        return "empty"
    low = text.lower()
    hit = next((b for b in BANNED if re.search(rf"\b{re.escape(b)}\b", low)), None)
    if hit:
        return f"banned phrase '{hit}'"
    if platform == "reddit" and re.search(r"https?://|www\.|\.com\b", low):
        return "link in a Reddit post (r/sportsbook rules)"
    limit = {"x": X_LIMIT, "reddit": REDDIT_LIMIT, "instagram": IG_LIMIT, "reddit_title": REDDIT_TITLE_LIMIT}[platform]
    n = x_length(text) if platform == "x" else len(text)
    if n > limit:
        return f"too long ({n} > {limit})"
    return None


def scrub_sources(text: str) -> str:
    """Remove RotoWire citations (research source only, never named in posts; user 2026-10-28)."""
    t = re.sub(r"(?i)\s*\((?:per|via|according to|from)?\s*rotowire[^)]*\)", "", text)
    t = re.sub(r"(?i)\b(?:per|via|according to)\s+rotowire(?:'s)?(?:\s+(?:projected\s+)?(?:lineups?|lineup notes|"
               r"notes|news|report|reporting))?\s*,?\s*", "", t)
    t = re.sub(r"(?i)\brotowire(?:'s)?\s+(?:projected\s+)?(lineups?|lineup notes|notes|news)\b", r"projected \1", t)
    # a sentence that now starts lowercase ("projected lineups have him...") gets its capital back
    return re.sub(r"(^|[.!?]\s+|\n)([a-z])", lambda m: m.group(1) + m.group(2).upper(), t)


def finalize(text: str | None, platform: str, name: str = "") -> str | None:
    """Last pass on every stored post: no 21+ line or "not betting advice" in the text, no ** bold on Reddit except
    the pick lines of the daily props post, no RotoWire mention, tidy blank lines. (User, 2026-10-26 / 10-28.)"""
    if not isinstance(text, str):          # None, or NaN from a DataFrame row
        return None
    t = re.sub(r"(?i)\s*(for entertainment\.\s*)?21\+\.?(\s*not betting advice\.?)?", "", text)
    t = re.sub(r"(?i)\s*not betting advice\.?", "", t)
    t = slop.fix(scrub_sources(t))            # no em dashes (an AI tell, 2026-10-31)
    if platform == "reddit" and name not in ("props", "potd"):
        t = t.replace("**", "")                   # parlay: its bold block is Unicode bold, so no ** anywhere
    if platform == "reddit" and name in ("potd", "props"):
        # bold only the POTD info block; props: whole-line pick headers, plus bold numbers (record, units, ROI, %:
        # user 2026-11-14); everything else plain
        keep = (lambda ln: ln.lstrip("*").startswith(HEADER_KEYS)) if name == "potd" else \
               (lambda ln: re.fullmatch(r"\*\*[^*]+\*\*", ln.strip()) is not None)
        num = lambda seg: (name == "props" and re.search(r"\d", seg) is not None
                           and re.fullmatch(r"[\s0-9+\-−.,%()u]*(for [0-9]+\.?|units|ROI)?", seg) is not None)
        t = "\n".join(ln if keep(ln) else
                      re.sub(r"\*\*([^*\n]+)\*\*", lambda m: "\0" + m.group(1) + "\0" if num(m.group(1)) else m.group(1), ln)
                      .replace("**", "").replace("\0", "**")
                      if "**" in ln else ln for ln in t.splitlines())
    if platform == "reddit" and name == "props":
        # pick header with its write-up right under it (two-space line break, no blank line), as the user posts;
        # the bold Record line keeps its blank line
        t = re.sub(r"(?m)^(\*\*(?!Record)[^*\n]+\*\*)[ \t]*\n[ \t]*\n(?=[^*\s])", r"\1  \n", t)
    # keep a trailing two-space hard break (POTD info block); drop other trailing whitespace
    t = "\n".join(ln.rstrip() + ("  " if ln.endswith("  ") and ln.strip() else "") for ln in t.splitlines())
    return re.sub(r"\n{3,}", "\n\n", t).strip()


def apply_copy(posts: list[dict], copy: dict | None, potd_record: dict | None = None,
               props_line: str | None = None, potd_head: str | None = None) -> list[dict]:
    """Swap template text for the agent's where it passes check_copy; the POTD Reddit title stays the template
    (r/sportsbook's required format), its body always starts with the record line, and the props Reddit post with
    the props record line."""
    if not copy:
        return posts
    rec_line = ""
    if potd_record is not None:
        r = potd_record
        rec_line = f"Record: {r['wins']}-{r['losses']}" + (f"-{r['pushes']}" if r["pushes"] else "")   # no units
    thread = (copy.get("props") or {}).get("x_thread") or []
    out = []
    for p in posts:
        name, platform = p["name"], p["platform"]
        if name.startswith("props_thread_"):
            i = int(name.rsplit("_", 1)[1]) - 1
            text = thread[i] if i < len(thread) else None
        else:
            text = (copy.get(name) or {}).get(platform)
        if text is None:
            out.append(p)
            continue
        if name == "potd" and platform == "reddit" and potd_head and "**Pick:**" not in text:
            text = f"{potd_head}\n\n{text.strip()}"
        elif name == "potd" and platform == "reddit" and rec_line and "Record:" not in text:
            text = f"{rec_line}\n\n{text.strip()}"
        if name == "props" and platform == "reddit" and props_line:
            # always our record line first (2026-10-29: "records" in the write-up used to suppress it)
            body = [ln for ln in text.strip().splitlines() if not ln.lstrip("*").startswith(RECORD_OPENERS)]
            text = f"{props_line}\n\n" + "\n".join(body).strip()
        text = scrub_sources(text)
        for m, w in slop.hits(text):
            print(f"AI-ism in agent copy {name}/{platform}: \"{m}\" ({w})")
        why = check_copy(text, platform)
        if why:
            print(f"agent copy for {name}/{platform} not used: {why}")
            out.append(p)
        else:
            out.append({**p, "body": text, "written_by": "agent"})
    return out
