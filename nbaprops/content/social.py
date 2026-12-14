"""Threads and Instagram posts (both through Buffer, user 2026-11-16: "just start automating").

Threads mirrors X: every X post (sheet, cashed, weekly, picks, parlay, X Studio) gets a `threads` row with the same
card and time. Changes: no 280 trimming is needed (500 limit), one topic tag instead of the X hashtag line (Threads
turns only one tag into a topic), and "cashed" recaps post with the card (no quote tweets there).

Instagram posts much less (research 2026-11-16: carousels get ~9x the saves and ~2x the reach of single images,
single images are falling; Stories reach followers daily without crowding the feed):
  * feed, every slate: ONE post `ig_picks` (cover list of the picks, each pick card, the alt parlay card, the
    season record card). Since 2026-11-18 (user) it is a REEL (reel.py: the same slides as a 9:16 slideshow video,
    shared to the feed; carousels reached almost no one at our size); the carousel is the fallback. Caption = the picks, the record, "link in bio" (links don't work in captions), 5 hashtags
    (Instagram's cap since Dec 2025).
  * feed, Mondays: `ig_weekly` carousel (weekly card + season card).
  * Stories: the morning cheat sheet (`ig_story`) and the cashed recaps (`ig_story_cashed_N`, max 2).
  * Since 2026-12-14 (user): the picks are Stories (`ig_story_pick_N`), and the feed gets 3 daily data Reels
    (reels_daily.py: `ig_reel_reveal` ~9:15, `ig_reel_sim` ~11:30, `ig_reel_quiz` ~2 PM). `ig_picks` is retired.
Slides live in content_posts.card = {"slides": [private paths], "urls": [public copies]}; image_path = the first.
"""
from __future__ import annotations

import re

from .captions import pick_line
from .cards import BOOK, fmt_num

IG_TAGS = "#NBAProps #PlayerProps #NBA #NBABets #PrizePicks"
THREADS_LIMIT = 500
SHORT = {"pts": "PTS", "reb": "REB", "ast": "AST", "fg3m": "3PM", "pra": "PRA", "pr": "P+R", "pa": "P+A", "ra": "R+A",
         "stl": "STL", "blk": "BLK", "tov": "TOV"}
_TAG_LINE = re.compile(r"\s*(#\w+\s*)+")


def threads_text(x_body: str) -> str:
    """X text -> Threads: drop hashtag-only lines, keep the first tag as the topic tag."""
    lines = x_body.splitlines()
    tags = [t for ln in lines if _TAG_LINE.fullmatch(ln) for t in re.findall(r"#\w+", ln)]
    text = "\n".join(ln for ln in lines if not _TAG_LINE.fullmatch(ln)).strip()
    text = re.sub(r"\n{3,}", "\n\n", text)
    if tags:
        text += f"\n\n{tags[0]}"
    return text[:THREADS_LIMIT]


def threads_post(x: dict) -> dict:
    """A Threads copy of an X post dict (store_posts input) or content_posts row."""
    keep = ("name", "slot", "post_date", "title", "image", "image_path", "post_at", "sort", "card", "video", "thumb")
    return {**{k: x[k] for k in keep if k in x}, "platform": "threads", "body": threads_text(x["body"])}


def is_story(name: str) -> bool:
    return str(name).startswith("ig_story")


def ig_meta(name: str, n_images: int, reel: bool = False) -> dict:
    """Buffer's InstagramPostMetadataInput (type + shouldShareToFeed are required)."""
    if is_story(name):
        return {"type": "story", "shouldShareToFeed": False}
    if reel:
        return {"type": "reel", "shouldShareToFeed": True}
    return {"type": "post", "shouldShareToFeed": True}     # several images = carousel (Buffer refuses 'carousel')


def _units(u) -> str:
    u = float(u or 0)
    return f"{'+' if u >= 0 else '-'}{abs(u):.1f}u"


def record_line(season: dict | None) -> str | None:
    if not season or not season.get("picks"):
        return None
    rec = f"{int(season['wins'])}-{int(season['losses'])}, {_units(season.get('units'))}"
    if season.get("kind") == "backtest":          # edge rule v2: label backtested numbers (marketing_record)
        return f"New model backtest ({season['card_label'].split('backtest ')[-1]} lines): {rec}. Live record from {season['live_start']}"
    if season.get("kind") == "live":
        return f"New model record {season['label']}: {rec}"
    return f"Model record since Nov 8: {rec}"


def cover_spec(props: list[dict], reel: bool = False) -> dict:
    """Slide 1: the picks as a ranked list (cards.studio_card 'list'); on the Reel it is the hook frame."""
    rows = []
    for c in props[:8]:
        line = c.get("sb_line") if c.get("sb_book") else c.get("best_line")
        line = line if line is not None else c.get("line")
        rows.append({"name": c["player_name"], "team": c.get("team"),
                     "value": f"{'O' if c['side'] == 'over' else 'U'} {fmt_num(line)} {SHORT.get(c['market'], '')}".strip()})
    if reel:
        n = len(rows)
        return {"type": "list", "title": f"{n} NBA prop{'s' if n != 1 else ''} our model likes tonight", "rows": rows,
                "note": "Each pick's card is next"}
    return {"type": "list", "title": "Tonight's model picks", "rows": rows, "note": "Swipe for each pick's card"}


def picks_caption(props: list[dict], ap: dict | None, day_label: str, season: dict | None, reel: bool = False) -> str:
    lines = [f"{i}. {pick_line(c)}" for i, c in enumerate(props, 1)]
    if ap and ap.get("legs"):
        lines.append(f"Alt line parlay: {len(ap['legs'])} legs at {ap['odds']:+d} ({BOOK.get(ap.get('book'), ap.get('book'))})")
    rec = record_line(season)
    return (f"Tonight's model picks 🏀 {day_label}\n\n" + "\n".join(lines)
            + ("\n\nEvery pick's card is in the video: our projection, the best line we found and his last 10." if reel
               else "\n\nSwipe for each card: our projection, the best line we found and his last 10.")
            + (f"\n\n{rec}" if rec else "")
            + "\n\nEvery pick is graded in public, losses included. Free projections and player pages: link in bio."
            + f"\n\n{IG_TAGS}")


def weekly_caption(ig_text: str) -> str:
    """captions.weekly()['instagram'] with at most 5 hashtags."""
    body = "\n".join(ln for ln in ig_text.splitlines() if not _TAG_LINE.fullmatch(ln)).strip()
    return re.sub(r"\n{3,}", "\n\n", body) + f"\n\n{IG_TAGS}"


def story_text(kind: str) -> str:
    """Stories show only the image; Buffer keeps this as the note."""
    return {"sheet": "Tonight's model cheat sheet", "cashed": "Cashed last night", "pick": "Tonight's pick"}.get(kind, "PropPredictor")
