"""X (Twitter) posts after the 2026-10-28 reboot: one pick per post with a bold headline, short bullets, a call to
action and a few hashtags; a morning model cheat sheet; a daily engagement question; "cashed" recaps; and a suggested
posting time for everything (Content page). Wording rotates by date and position so no two days read the same.

Bold: X has no markdown, so headlines use Unicode mathematical bold letters/digits (counted as 2 characters by X).
"""
from __future__ import annotations

import datetime as dt
import random

from .cards import BOOK, fmt_num, fmt_price
from .captions import STAT_FULL, check_copy

_BOLD = {**{chr(ord("A") + i): chr(0x1D400 + i) for i in range(26)},
         **{chr(ord("a") + i): chr(0x1D41A + i) for i in range(26)},
         **{chr(ord("0") + i): chr(0x1D7CE + i) for i in range(10)}}

POTD_LABELS = ["🏀 NBA Pick of the Day", "🎯 POTD", "🔒 Today's POTD", "📌 Pick of the Day", "🏀 POTD drop"]
PICK_LABELS = ["📊 Model play", "🎯 Prop to watch", "🏀 Model pick", "📈 Value spot", "🔎 Model lean",
               "💡 Prop of interest", "🏀 Tonight's play"]
CTAS = ["Drop a 🟢 if you're on it", "🟢 if you're tailing, 🔴 if you're fading", "On it or off it? 👇",
        "Who's riding with us tonight? 👇", "Tail or fade? Let us know 👇", "Like if you're in 🫡",
        "What's your take? 👇", "Reply with your play for this game 👇"]
TAG_SETS = [["#NBAProps", "#PlayerProps", "#GamblingX"], ["#NBA", "#NBABets", "#PrizePicks"],
            ["#PlayerProps", "#NBAPicks", "#Underdog"], ["#NBAProps", "#GamblingX", "#NBABets"],
            ["#NBAPicks", "#PlayerProps", "#PrizePicks"]]
SHEET_INTROS = ["Every prop on here hit in at least 8 of the last 10, and our model projects it again tonight.",
                "Hot streaks are cheap. Hot streaks the model agrees with are not. Tonight's list:",
                "8/10 or better lately AND over the line in our projections tonight.",
                "Cashing in 80%+ of their last 10, and the model still likes them tonight 👇",
                "Last-10 hit rates of 80%+ that our numbers back up tonight:"]
SHEET_INTROS_80 = ["Props that cashed in 7+ of the last 10, and our model projects them again tonight.",
                   "High hit rates lately, and the model agrees tonight 👇",
                   "These keep hitting, and our projections clear the line again tonight:"]
SHEET_TITLES = ["📋 NBA Model Cheat Sheet", "🧾 Tonight's Model Cheat Sheet", "📋 Model x Streak Sheet",
                "🏀 NBA Cheat Sheet"]
RECAP_OPENERS = ["✅ CASHED", "✅ That's a winner", "✅ Cash it", "✅ Another one", "✅ In the bank"]
RECAP_TAILS = ["On to tonight.", "Tonight's card drops this morning.", "Graded, like every pick.",
               "Every pick is graded, wins and losses.", "Next one's on the way."]
QUESTIONS = ["{n} games tonight. Which one are you watching first? 👀",
             "Biggest injury news of the day: {news}. Who benefits most? 👇",
             "{n}-game slate tonight. Overs or unders kind of night? 👇",
             "If you could only bet one prop tonight, which is it? 👇",
             "Which line looks the most off to you tonight? 👇",
             "Who's the best under on tonight's {n}-game slate? 👇",
             "One player prop you're confident in tonight. Go 👇"]


def bold(s: str) -> str:
    return "".join(_BOLD.get(ch, ch) for ch in s)


def _rng(day: dt.date, salt: int) -> random.Random:
    return random.Random(day.toordinal() * 1009 + salt)


def choose(pool: list, day: dt.date, salt: int, i: int = 0):
    """Pool item for the day; consecutive i (posts the same day) never repeat until the pool runs out."""
    return pool[(_rng(day, salt).randrange(len(pool)) + i) % len(pool)]


def offer_of(c: dict) -> tuple:
    if c.get("sb_book"):
        return c["sb_book"], c.get("sb_line"), c.get("sb_price")
    return c.get("best_book"), c.get("best_line"), c.get("best_price")


def headline(c: dict) -> str:
    book, line, price = offer_of(c)
    line = line if line is not None else c["line"]
    play = f"{c['player_name']} {c['side'].capitalize()} {fmt_num(line)} {STAT_FULL.get(c['market'], c['stat_label'])}"
    return bold(play) + (f" ({fmt_price(price)} {BOOK.get(book, book)})" if price is not None else "")


def template_bullets(c: dict, day: dt.date, salt: int) -> str:
    """Fallback bullets from our numbers when the agent sent none (2-3 lines, varied)."""
    out = [f"- Projection {fmt_num(c['projection'])} vs the line at {fmt_num(c['line'])}"]
    if c.get("l10_n"):
        out.append(choose([f"- {c['l10_hits']}/{c['l10_n']} {c['side']} in his last {c['l10_n']}",
                           f"- {c['side'].capitalize()} in {c['l10_hits']} of his last {c['l10_n']}",
                           f"- Last 10: {c['l10_hits']}/{c['l10_n']} {c['side']}, avg {fmt_num(c.get('l10_avg'))}"],
                          day, salt))
    offers = [o for o in c.get("offers") or [] if not o.get("suspended")]
    book, line, _ = offer_of(c)
    worse = [o for o in offers if o["book"] != book and line is not None and o["line"] != line]
    if worse:
        out.append(f"- Best number at {BOOK.get(book, book)}; others are at {fmt_num(worse[0]['line'])}")
    elif c.get("proj_min") is not None:
        out.append(f"- Projected for {fmt_num(c['proj_min'], 0)} minutes")
    return "\n".join(out[:3])


def clean_bullets(text: str | None) -> str | None:
    if not isinstance(text, str) or not text.strip():
        return None
    lines = [ln.strip() for ln in text.strip().splitlines() if ln.strip()]
    return "\n".join(ln if ln.startswith(("-", "•", "▫", "✅", "📈", "🔹")) else f"- {ln}" for ln in lines[:4])


def pick_post(c: dict, bullets: str | None, day: dt.date, salt: int, potd: bool = False,
              record: str | None = None) -> str:
    """Bold headline + bullets + CTA + hashtags, trimmed to 280 (X counts bold characters as 2)."""
    label = choose(POTD_LABELS, day, 0) if potd else choose(PICK_LABELS, day, 1, salt)
    if record:
        label = f"{label} ({record})"
    body = clean_bullets(bullets) or template_bullets(c, day, salt)
    cta = choose(CTAS, day, 31, salt)
    tags = " ".join(choose(TAG_SETS, day, 57, salt))
    for parts in ((label, headline(c), body, cta, tags), (label, headline(c), body, cta), (label, headline(c), body),
                  (label, headline(c), "\n".join(body.splitlines()[:2])),
                  (label, headline(c), template_bullets(c, day, salt))):
        text = "\n\n".join(p for p in parts if p)
        if check_copy(text, "x") is None:
            return text
    return f"{label}\n\n{headline(c)}"


def sheet_rows(cands, n: int = 10, min_rows: int = 5) -> tuple[list[dict], bool]:
    """Props that hit in >= 80% of the player's last 10 games (>= 5 games; last season / playoffs count when this
    season is short) that the model still projects to clear (a candidate's side is the model's side); one per player,
    best hit rate first, then games, then edge strength. Fewer than `min_rows` players -> >= 70%.
    Returns (rows, strict: the 80% bar was used). User 2026-10-29: was "every game this season"."""
    if cands is None or len(cands) == 0:
        return [], True
    # lighter screen than the POTD's `clean` (2026-10-29: a 3-game slate left 2 clean streaks): only real risks out
    ok = ((cands["p_play"].fillna(1) >= 0.85) & cands["injury_status"].isna() & (cands["book_count"].fillna(0) >= 2))
    ok &= cands["line"] > 0.5                    # 0.5 lines hit almost by default (user, 2026-10-29)
    x = cands[ok & (cands["l10_n"].fillna(0) >= 5)].copy()
    x["rate"] = x["l10_hits"] / x["l10_n"]
    strict = x.loc[x["rate"] >= 0.8, "player_key"].nunique() >= min_rows
    x = x[x["rate"] >= (0.8 if strict else 0.7)]
    x = x.sort_values(["rate", "l10_n", "edge_ratio"], ascending=False).drop_duplicates("player_key")
    return x.head(n).to_dict("records"), strict


def sheet_post(rows: list[dict], day: dt.date, streak_only: bool = True) -> dict:
    lines = []
    for r in rows:
        book, line, _ = offer_of(r)
        line = line if line is not None else r["line"]
        lines.append(f"{r['player_name']} {'O' if r['side'] == 'over' else 'U'} {fmt_num(line)} {r['stat_label']} "
                     f"({r['l10_hits']}/{r['l10_n']} L{r['l10_n']})")
    title = choose(SHEET_TITLES, day, 3)
    intro = choose(SHEET_INTROS if streak_only else SHEET_INTROS_80, day, 5)
    tags = " ".join(choose(TAG_SETS, day, 9))
    x = f"{title}\n\n{intro}\n\n🔖 Bookmark for tonight\n\n{tags}"
    ig = (f"{title}\n\n{intro}\n\n" + "\n".join(f"✅ {ln}" for ln in lines) +
          "\n\nSave this for tonight. Full board free, link in bio.\n\n#NBA #NBAProps #PlayerProps #PrizePicks "
          "#Underdog #NBABets")
    return {"x": x, "instagram": ig}


def parlay_post(text: str, day: dt.date) -> str:
    """The overs list with a rotating call to action and hashtags (dropped if over 280)."""
    full = f"{text}\n\n{choose(CTAS, day, 91)}\n\n{' '.join(choose(TAG_SETS, day, 93))}"
    return full if check_copy(full, "x") is None else text


def question_post(n_games: int, news: str | None, day: dt.date) -> str:
    pool = [q for q in QUESTIONS if "{news}" not in q or news]
    q = choose(pool, day, 77)
    return q.format(n=n_games, news=news or "")


def parlay_recap(legs: list[dict], day: dt.date) -> str:
    """'Cashed' post for an alt parlay whose legs all hit (void legs left out)."""
    stat = lambda m: STAT_FULL.get(m, m)
    lines = "\n".join(f"✅ {x['player_name']} {int(round(float(x['line']) + 0.5))}+ {stat(x['market'])} "
                      f"({fmt_num(float(x['actual']), 0)})" for x in legs if x.get("result") == "win")
    return f"{choose(RECAP_OPENERS, day, 17)}\n\n{bold('Alt line parlay')}\n{lines}\n\n{choose(RECAP_TAILS, day, 19)}"


def recap_post(row: dict, day: dt.date, salt: int) -> str:
    play = (f"{row['player_name']} {row['side'].capitalize()} {fmt_num(float(row['line']))} "
            f"{STAT_FULL.get(row['market'], row['market'])}")
    actual = fmt_num(float(row["actual"]), 0) if row.get("actual") is not None else "-"
    opener = choose(RECAP_OPENERS, day, 11, salt)
    tail = choose(RECAP_TAILS, day, 13, salt)
    return f"{opener}\n\n{bold(play)}\nFinished with {actual}.\n\n{tail}"


def clock(t: dt.datetime) -> str:
    h = t.hour % 12 or 12
    return f"{h}:{t.minute:02d} {'AM' if t.hour < 12 else 'PM'}"


def pick_schedule(day: dt.date, now_et: dt.datetime, first_tip_et: dt.datetime | None, n_props: int) -> dict[str, str]:
    """Suggested ET posting times: POTD first, the question 30 min later, then one prop every ~45 min, the overs card
    last; everything at least 30 min before the first tip (compressed on early-tip days)."""
    start = max(dt.datetime.combine(day, dt.time(11, 0), now_et.tzinfo), now_et + dt.timedelta(minutes=10))
    start = start.replace(minute=(start.minute // 5) * 5, second=0, microsecond=0)
    end = (first_tip_et - dt.timedelta(minutes=30)) if first_tip_et else start + dt.timedelta(hours=6)
    end = max(end, start + dt.timedelta(minutes=30))
    slots = n_props + 2                              # question + props + overs after the POTD
    gap = min(dt.timedelta(minutes=45), (end - start) / max(slots, 1))
    gap = dt.timedelta(minutes=max(10, int(gap.total_seconds() // 300) * 5))
    times = {"potd": start, "question": start + gap}
    for i in range(1, n_props + 1):
        times[f"x_prop_{i}"] = start + gap * (i + 1)
    times["parlay"] = start + gap * (n_props + 2)
    return {k: clock(v) for k, v in times.items()}
