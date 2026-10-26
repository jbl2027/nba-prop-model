"""Per-platform post text. Plain templates; the morning agent may replace `notes` (the one-line "why") per pick.

Reddit: no links in r/sportsbook (POTD rules) and no hype; X: short, one image; IG: caption + hashtags.
"""
from __future__ import annotations

from .cards import BOOK, fmt_num, fmt_price, tip_et

RG = "21+. Not betting advice."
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


def potd(c: dict, record: dict, day_label: str, note: str | None) -> dict:
    rec = f"{record['wins']}-{record['losses']}" + (f"-{record['pushes']}" if record["pushes"] else "")
    u = f"{'+' if record['units'] >= 0 else ''}{record['units']:.1f}u"
    reddit = (f"**Record: {rec} ({u})**\n\n"
              f"**{day_label} POTD: {pick_line(c)}**\n\n"
              f"{c['matchup']}, {tip_et(c['tip_utc'])}\n\n"
              f"**Why:** {why(c, note)}\n\n"
              f"- {c.get('season_avg_label') or 'Season avg'}: {fmt_num(c.get('season_avg'))} | "
              f"Last 10 avg: {fmt_num(c.get('l10_avg'))}\n"
              f"- Model projection: {fmt_num(c['projection'])}\n\n"
              f"Every pick tracked and graded, wins and losses. {RG}")
    x = (f"POTD {day_label} 🏀\n\n{pick_line(c)}\n\nProj {fmt_num(c['projection'])} · "
         f"L10 {c['l10_hits']}/{c['l10_n']} {c['side']}\nRecord: {rec} ({u})\n\n{RG}")
    return {"reddit_title": f"POTD {day_label}: {c['player_name']} {c['side'].capitalize()} {fmt_num(c.get('sb_line') or c['line'])} "
                            f"{c['stat_label']} | Record {rec}",
            "reddit": reddit, "x": x}


def props(cs: list[dict], notes: dict, day_label: str) -> dict:
    lines = [f"**{pick_line(c)}**: {why(c, notes.get(c['key']))}" for c in cs]
    body = "\n\n".join(lines)
    reddit = (f"Model props for {day_label}. Projection vs line, minutes and recent form checked; "
              f"anything with injury or role-change risk left out.\n\n{body}\n\n{RG}")
    x_lines = "\n".join(f"• {pick_line(c)}" for c in cs)
    return {"reddit": reddit,
            "x": f"Model props {day_label} 📊\n\n{x_lines}\n\nEvery pick graded publicly. {RG}",
            "x_thread": [f"{pick_line(c)}\n\nProj {fmt_num(c['projection'])} · L10 avg {fmt_num(c.get('l10_avg'))} · "
                         f"{c['l10_hits']}/{c['l10_n']} {c['side']}" for c in cs]}


def parlay(cs: list[dict], day_label: str) -> dict:
    legs = "\n".join(f"✅ {c['player_name']} O {fmt_num(c['best_line'])} {c['stat_label']} (proj {fmt_num(c['projection'])})"
                     for c in cs)
    return {"instagram": f"Tonight's model overs, {day_label} 🏀\n\n{legs}\n\nEvery projection above the line, "
                         f"{len(cs)} different games. Full slate free, link in bio.\n\nFor entertainment. {RG}\n\n{TAGS}",
            "x": f"{len(cs)} model overs for tonight 🏀\n\n{legs}\n\n{RG}"}


def results(day_label: str, potd_row: dict | None, rec: dict, pr: dict, site: dict | None,
            season: dict | None = None) -> dict:
    u = lambda x: f"{'+' if x >= 0 else ''}{x:.1f}u"
    r = f"{rec['wins']}-{rec['losses']}" + (f"-{rec['pushes']}" if rec["pushes"] else "")
    p = f"{pr['wins']}-{pr['losses']}" + (f"-{pr['pushes']}" if pr["pushes"] else "")
    head = (f"POTD: {potd_row['player_name']} {potd_row['side'].capitalize()} {fmt_num(potd_row['line'])} "
            f"{potd_row['stat_label']}: {potd_row['result'].upper()} (final {fmt_num(potd_row.get('actual'), 0)})\n"
            if potd_row else "")
    site_line = (f"All flagged edges: {site['wins']}-{site['losses']} ({site['hit_rate'] * 100:.1f}%, "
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


def weekly(week_label: str, days: list[dict], wk: dict, props: dict, site7: dict | None, alltime: dict) -> dict:
    def u(x):
        return f"{'+' if x >= 0 else ''}{x:.1f}u"

    def wl(r):
        return f"{r['wins']}-{r['losses']}" + (f"-{r['pushes']}" if r["pushes"] else "")

    mark = {"win": "✅", "loss": "❌", "push": "➖", "void": "➖"}
    lines = [f"{d['dow']}: {mark.get(d.get('result'), '·')} {d['pick']}" if d.get("pick") else f"{d['dow']}: no pick"
             for d in days]
    extras = []
    if props["wins"] + props["losses"] + props["pushes"]:
        extras.append(f"Highlighted picks: {wl(props)} ({u(props['units'])})")
    if site7 and site7.get("picks"):
        extras.append(f"Every flagged edge, last 7 days: {site7['wins']}-{site7['losses']} "
                      f"({site7['hit_rate'] * 100:.1f}%, {u(site7['units'])})")
    head = f"POTD this week: {wl(wk)} ({u(wk['units'])}) · all-time {wl(alltime)} ({u(alltime['units'])})"
    title = f"Weekly results {week_label}: POTD {wl(wk)} ({u(wk['units'])})"
    if site7 and site7.get("picks"):
        title += f", every flagged edge {site7['hit_rate'] * 100:.1f}%"
    reddit = (f"**{head}**\n\n" + "\n\n".join(lines) + "".join(f"\n\n{x}" for x in extras)
              + f"\n\nEvery pick was posted before tip and graded automatically, losses included. {RG}")
    x = f"Week {week_label} 🧾\n\n{head}\n" + "".join(f"{e}\n" for e in extras) + f"\nAll graded, losses included. {RG}"
    ig = (f"This week's receipts 🧾 {week_label}\n\n{head}\n\n" + "\n".join(lines) + "".join(f"\n\n{e}" for e in extras)
          + f"\n\nEvery pick graded in public. Link in bio.\n\n{RG}\n\n{TAGS}")
    return {"reddit_title": title, "reddit": reddit, "x": x, "instagram": ig}
