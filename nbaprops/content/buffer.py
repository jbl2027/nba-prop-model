"""Buffer (publish.buffer.com) for the X posts: every stored X post becomes a Buffer post with its caption, its card
(public image URL) and its suggested time (sql/039, user 2026-11-15).

Posts dated before AUTO_FROM go in as DRAFTS (custom time kept; the user approves them in Buffer). From AUTO_FROM
(user's go, 2026-11-16: "turn it onto automatic posting for tmrw") they are SCHEDULED at their time and publish
without review. Rollback: AUTO_FROM = None. If the free plan's 10-scheduled limit is hit, the post is saved as a
draft instead and the run fails loudly; a tweet X rejects at publish time (status "error") fails the run too.

GraphQL API, https://api.buffer.com, personal key BUFFER_API_KEY (never print it). Free plan: 10 scheduled posts per
channel at a time (drafts don't count), 1,000 requests per channel per 30 days, so one sync + one create per post.
Dedupe: content_posts.buffer_id; a post is created once and only edited (while still draft/scheduled) after that.
"Cashed" recaps quote the original tweet (metadata.twitter.retweet) once Buffer has sent it (buffer_link).
Threads + Instagram (2026-11-16, user: automate straight away): content_posts rows with platform 'threads' (a copy of
every X post, nbaprops/content/social.py) and 'instagram' (one daily carousel, a Monday carousel, Stories), same flow,
same AUTO_FROM, one Buffer channel each. Reddit is untouched (posted by hand from the Content page).
"""
from __future__ import annotations

import datetime as dt
import os
import re
import secrets
from zoneinfo import ZoneInfo

import requests

from nbaprops import db

AUTO_FROM: dt.date | None = dt.date(2026, 11, 17)
API = "https://api.buffer.com"
ORG_ID = "6af9496bd5b4ae0adbd47e93"          # "My organization" (ids are not secrets)
CHANNEL_ID = "6afa59ceece6dfde5fdc7295"      # X @PropPredictorAI
CHANNELS = {"x": CHANNEL_ID,
            "threads": "6afb31a3ece6dfde5fe6d360",       # Threads prop.predictor
            "instagram": "6afb31cdece6dfde5fe6d4d3"}     # Instagram prop.predictor (business)
PLATFORMS = tuple(CHANNELS)
TAGS = {"picks": "6afa5bcbff465c57dac57e77", "results": "6afa5bcc8e87c256a3a48587",
        "studio": "6afa5bcc60a910801c5e879b"}
PUBLIC_BUCKET = "content-x"                  # public: Buffer fetches the image at publish time (no upload API)
PRIVATE_BUCKET = "content"
ET = ZoneInfo("America/New_York")
OPEN = ("draft", "scheduled", "needs_approval")
COLS = ("buffer_id", "buffer_status", "buffer_error", "buffer_link", "buffer_body", "buffer_due", "buffer_synced_at",
        "image_url")


def _env() -> None:
    try:                                         # local runs: .env (Actions passes the secret as an env var)
        from dotenv import load_dotenv
        load_dotenv(os.path.join(os.path.dirname(__file__), "..", "..", ".env"))
    except ImportError:
        pass


def enabled() -> bool:
    _env()
    return bool(os.environ.get("BUFFER_API_KEY", "").strip())


def gql(query: str, variables: dict | None = None) -> dict:
    _env()
    key = os.environ["BUFFER_API_KEY"].strip()
    r = requests.post(API, json={"query": query, "variables": variables or {}}, timeout=60,
                      headers={"Authorization": f"Bearer {key}", "Content-Type": "application/json"})
    if r.status_code == 429:
        raise RuntimeError(f"Buffer rate limit (retry after {r.headers.get('Retry-After')} s)")
    r.raise_for_status()
    j = r.json()
    if j.get("errors"):
        raise RuntimeError(f"Buffer: {j['errors'][0].get('message', '')[:300]}")
    return j["data"]


# Buffer's input types (introspected 2026-11-16): required = non-null without a default. check_input() refuses anything
# else before a request is spent, so a missing / unknown field fails loudly in tests and runs (channelId was missing
# on 2026-11-16 and every post failed). tests/test_buffer.py compares against the live schema when the key is set.
CREATE_FIELDS = {"aiAssisted", "assets", "channelId", "draftId", "dueAt", "ideaId", "metadata", "mode", "needsApproval",
                 "saveToDraft", "schedulingType", "source", "tagIds", "text"}
CREATE_REQUIRED = {"channelId", "mode", "schedulingType"}
EDIT_FIELDS = {"id", "aiAssisted", "approvalChange", "assets", "draftId", "dueAt", "ideaId", "metadata", "mode",
               "saveToDraft", "schedulingType", "source", "tagIds", "text"}
EDIT_REQUIRED = {"id"}
FAILED_FILE = os.path.join(os.path.dirname(__file__), "..", "..", "data", "buffer_failed.txt")


def check_input(inp: dict, edit: bool = False) -> dict:
    fields, req = (EDIT_FIELDS, EDIT_REQUIRED) if edit else (CREATE_FIELDS, CREATE_REQUIRED)
    bad, missing = set(inp) - fields, {k for k in req if inp.get(k) in (None, "")}
    if bad or missing:
        raise ValueError(f"Buffer {'edit' if edit else 'create'} input: unknown {sorted(bad)}, missing {sorted(missing)}")
    return inp


def edit_input(buffer_id: str, inp: dict) -> dict:
    return check_input({"id": buffer_id, **{k: v for k, v in inp.items() if k != "channelId"}}, edit=True)


POST_FIELDS = "id status dueAt externalLink error { message }"
CREATE = ("mutation($i: CreatePostInput!){ createPost(input:$i){ __typename ... on PostActionSuccess { post { "
          + POST_FIELDS + " } } ... on MutationError { message } } }")
EDIT = ("mutation($i: EditPostInput!){ editPost(input:$i){ __typename ... on PostActionSuccess { post { "
        + POST_FIELDS + " } } ... on MutationError { message } } }")
DELETE = "mutation($i: DeletePostInput!){ deletePost(input:$i){ __typename } }"
LIST = ("query($o: OrganizationId!, $c: [ChannelId!], $s: DateTime){ posts(first: 100, input:{organizationId:$o, "
        "filter:{channelIds:$c, createdAt:{start:$s}}}){ edges { node { " + POST_FIELDS + " } } } }")


# User 2026-12-04: no more "every NBA pick since Nov 19" running-record posts from X Studio (docs/CONTENT_XSTUDIO.md 00).
RECORD_POST = re.compile(
    r"\b(every|all)\b[^.\n]{0,40}\b(picks?|props?|edges?|plays?|flags?)\b[^.\n]{0,60}\bsince\b"
    r"|\bsince (nov(ember)?\.? ?19|the new (edge )?rule)\b[^.\n]{0,80}\b\d{2,3}-\d{2,3}\b"
    r"|\b\d{2,3}-\d{2,3}(-\d+)?\b[^.\n]{0,80}\bsince (nov(ember)?\.? ?19|the new (edge )?rule)\b",
    re.I)


def blocked(row: dict) -> bool:
    """X Studio posts (and their Threads copies) whose point is the running record never go to Buffer."""
    return row.get("slot") == "studio" and bool(RECORD_POST.search(row.get("body") or ""))


def category(slot: str) -> str:
    return {"picks": "picks", "studio": "studio", "ncaab": "picks", "launch": "studio"}.get(slot, "results")      # results / sheet / weekly / cashed


def due_utc(day: dt.date, post_at: str | None, now: dt.datetime | None = None) -> dt.datetime:
    """'11:45 AM' or '13:00' (ET) on day -> UTC; never earlier than 10 min from now (Buffer refuses the past)."""
    now = now or dt.datetime.now(dt.timezone.utc)
    t = None
    if post_at:
        m = re.fullmatch(r"\s*(\d{1,2}):(\d{2})\s*([AaPp][Mm])?\s*", post_at)
        if m:
            h, mi = int(m.group(1)), int(m.group(2))
            if m.group(3):
                h = h % 12 + (12 if m.group(3).lower() == "pm" else 0)
            t = dt.datetime.combine(day, dt.time(h, mi), ET).astimezone(dt.timezone.utc)
    floor = now + dt.timedelta(minutes=10)
    return max(t or floor, floor)


def public_copy(post_date, private_path: str | None, known: dict | None = None, ext: str = "png",
                content_type: str = "image/png") -> str | None:
    """Public URL for a card: copied from the private bucket once (random name, so it can't be guessed); `known` maps
    private path -> public URL already made (X and Threads share one copy)."""
    if not private_path:
        return None
    if known is not None and known.get(private_path):
        return known[private_path]
    data = db.storage_get(PRIVATE_BUCKET, private_path)
    if not data:
        return None
    path = f"{post_date}/{secrets.token_urlsafe(12)}.{ext}"
    db.storage_put(PUBLIC_BUCKET, path, data, content_type)
    url = f"{os.environ['SUPABASE_URL'].strip().rstrip('/')}/storage/v1/object/public/{PUBLIC_BUCKET}/{path}"
    if known is not None:
        known[private_path] = url
    return url


def public_image(row: dict, known: dict | None = None) -> str | None:
    if row.get("image_url"):
        return row["image_url"]
    return public_copy(row["post_date"], row.get("image_path"), known)


def slides(row: dict) -> list[str]:
    card = row.get("card")
    return list(card.get("slides") or []) if isinstance(card, dict) else []


def public_slides(row: dict, known: dict | None = None) -> list[str]:
    """Carousel slides (social.py: card.slides); public copies are kept in card.urls."""
    card = row["card"] if isinstance(row.get("card"), dict) else {}
    urls = card.get("urls") or []
    if urls and len(urls) == len(card.get("slides") or []):
        return urls
    return [u for u in (public_copy(row["post_date"], p, known) for p in card.get("slides") or []) if u]


def public_reel(row: dict, known: dict | None = None) -> dict | None:
    """A video post (card.video + card.thumb private paths: the Instagram Reel from reel.py, or a launch video on any
    platform) -> public video + cover URLs, kept in card."""
    card = row["card"] if isinstance(row.get("card"), dict) else {}
    if not card.get("video"):
        return None
    if card.get("video_url") and card.get("thumb_url"):
        return {"video_url": card["video_url"], "thumb_url": card["thumb_url"]}
    v = public_copy(row["post_date"], card["video"], known, "mp4", "video/mp4")
    t = public_copy(row["post_date"], card.get("thumb"), known)
    return {"video_url": v, "thumb_url": t} if v else None


def public_path(url: str | None) -> str | None:
    marker = f"/object/public/{PUBLIC_BUCKET}/"
    return url.split(marker, 1)[1] if url and marker in url else None


def tweet_id(link: str | None) -> str | None:
    m = re.search(r"/status/(\d+)", link or "")
    return m.group(1) if m else None


def auto(day: dt.date) -> bool:
    return AUTO_FROM is not None and day >= AUTO_FROM


def post_input(row: dict, image: str | None, quote: str | None, now: dt.datetime | None = None,
               images: list[str] | None = None, video: dict | None = None) -> dict:
    """Buffer CreatePostInput for one content_posts row; `images` = carousel slides, `video` = a video
    ({video_url, thumb_url}; a Reel on Instagram; wins over the image / slides)."""
    day = dt.date.fromisoformat(str(row["post_date"])[:10])
    platform = row.get("platform") or "x"
    i = {"text": row["body"], "channelId": CHANNELS[platform], "schedulingType": "automatic", "mode": "customScheduled",
         "dueAt": due_utc(day, row.get("post_at"), now).strftime("%Y-%m-%dT%H:%M:%S.000Z"),
         "saveToDraft": not auto(day), "tagIds": [TAGS[category(row["slot"])]]}
    imgs = images or ([image] if image else [])
    if quote and platform == "x":                # quote tweet: the original already shows the card
        i["metadata"] = {"twitter": {"retweet": {"id": quote, "comment": row["body"]}}}
    elif video:
        i["assets"] = [{"video": {"url": video["video_url"]}}]   # no thumbnailUrl: Buffer refuses it (2026-11-21)
    elif imgs:
        i["assets"] = [{"image": {"url": u}} for u in imgs[:10]]
    if platform == "instagram":
        from .social import ig_meta
        i["metadata"] = {"instagram": ig_meta(row["name"], len(imgs[:10]), reel=bool(video))}
    return i


def _save(row: dict, fields: dict) -> None:
    db.update("content_posts", {"post_date": f"eq.{row['post_date']}", "slot": f"eq.{row['slot']}",
                                "name": f"eq.{row['name']}", "platform": f"eq.{row.get('platform') or 'x'}"}, fields)


def _post_fields(p: dict) -> dict:
    return {"buffer_id": p["id"], "buffer_status": p.get("status"), "buffer_link": p.get("externalLink"),
            "buffer_error": (p.get("error") or {}).get("message"), "buffer_due": p.get("dueAt"),
            "buffer_synced_at": dt.datetime.now(dt.timezone.utc).isoformat()}


def sync(days: int = 3) -> int:
    """One request: status, tweet link and error of every Buffer post created in the last few days."""
    start = (dt.datetime.now(dt.timezone.utc) - dt.timedelta(days=days)).strftime("%Y-%m-%dT%H:%M:%S.000Z")
    by_id = {}
    for ch in CHANNELS.values():                 # one request per channel (100 posts each)
        by_id.update({e["node"]["id"]: e["node"]
                      for e in gql(LIST, {"o": ORG_ID, "c": [ch], "s": start})["posts"]["edges"]})
    since = (dt.datetime.now(ET).date() - dt.timedelta(days=days)).isoformat()
    rows = db.select("content_posts", "post_date,slot,name,platform,buffer_id,buffer_status,buffer_link",
                     {"platform": f"in.({','.join(PLATFORMS)})", "post_date": f"gte.{since}", "buffer_id": "not.is.null"})
    n = 0
    for r in rows.to_dict("records") if len(rows) else []:
        p = by_id.get(r["buffer_id"])
        if p is None:                            # deleted in Buffer by the user: never recreate it
            if r.get("buffer_status") != "deleted":
                _save(r, {"buffer_status": "deleted"})
            continue
        if (p.get("status"), p.get("externalLink")) != (r.get("buffer_status"), r.get("buffer_link")):
            _save(r, _post_fields(p))
            n += 1
            if p.get("status") == "error":       # refused at publish time: tell the user (once, on the change)
                _flag_failure(f"{r.get('platform') or 'x'} {r['slot']}/{r['name']} ({r['post_date']}) failed to publish: "
                              f"{(p.get('error') or {}).get('message', '')}"[:400])
    return n


def quote_for(row: dict, originals: list[dict]) -> str | None:
    """A cashed recap reuses the original pick's card (image_path): quote that tweet once it is live."""
    if not str(row["name"]).startswith("cashed") or not row.get("image_path"):
        return None
    for o in originals:
        if o.get("image_path") == row["image_path"] and o.get("buffer_link"):
            return tweet_id(o["buffer_link"])
    return None


def mirror_threads(day: dt.date) -> int:
    """X posts with no Threads copy yet (X Studio rows come from the agent's SQL submit, not store_posts) get one; an
    unsent copy follows its X post's text and card. Needs sql/041 (platform 'threads')."""
    import pandas as pd
    from .social import threads_post
    rows = db.select("content_posts", "*", {"platform": "in.(x,threads)", "post_date": f"eq.{day}"})
    if rows.empty:
        return 0
    rows = [{k: (None if isinstance(v, float) and v != v else v) for k, v in r.items()} for r in rows.to_dict("records")]
    th = {(r["slot"], r["name"]): r for r in rows if r["platform"] == "threads"}
    new = []
    for x in (r for r in rows if r["platform"] == "x"):
        t, want = th.get((x["slot"], x["name"])), threads_post(x)
        if t is None:
            new.append({k: v for k, v in want.items() if k != "card"})
        elif not t.get("buffer_id") and (t["body"], t.get("image_path")) != (want["body"], x.get("image_path")):
            _save(t, {"body": want["body"], "image_path": x.get("image_path"), "image_url": None})
    if new:
        db.upsert("content_posts", pd.DataFrame(new), "post_date,slot,name,platform")
    return len(new)


STUDIO_GAP_DAYS = 1        # user 2026-12-12: back to DAILY, 1 post a day (was 5 = weekly from 2026-12-09, "slop");
                           # a studio post needs the previous one STUDIO_GAP_DAYS+ days earlier, max 1 per day


def studio_allowed(day: dt.date, rows: list[dict]) -> str | None:
    """The one X Studio post (by name) that may publish on `day`: none if a studio post went out / is queued in the last
    STUDIO_GAP_DAYS - 1 days, else the day's first studio post. Threads copies follow their X post."""
    since = (day - dt.timedelta(days=STUDIO_GAP_DAYS - 1)).isoformat()
    prev = db.select("content_posts", "post_date,buffer_status",
                     {"slot": "eq.studio", "platform": "eq.x", "post_date": f"gte.{since}"})
    prev = prev.to_dict("records") if len(prev) else []
    if any(str(r["post_date"]) < day.isoformat() and r.get("buffer_status") in ("sent", "sending", "scheduled", "draft")
           for r in prev):
        return None
    mine = sorted((r for r in rows if r.get("slot") == "studio" and (r.get("platform") or "x") == "x"),
                  key=lambda r: (r.get("buffer_status") not in ("sent", "sending", "scheduled", "draft"), r.get("sort") or 0))
    return mine[0]["name"] if mine else None


def push(day: dt.date) -> dict:
    """Create (once) or update (while open) a Buffer post for every X / Threads / Instagram post stored for `day`."""
    try:
        mirror_threads(day)
    except Exception as e:                       # noqa: BLE001 - e.g. sql/041 not run yet: X still goes out
        _flag_failure(f"Threads copies for {day} not made: {e}"[:400])
    rows = db.select("content_posts", "*", {"platform": f"in.({','.join(PLATFORMS)})", "post_date": f"eq.{day}"},
                     order="sort")
    if rows.empty:
        return {"created": 0, "edited": 0, "failed": 0}
    rows = rows.to_dict("records")
    known = {r["image_path"]: r["image_url"] for r in rows
             if isinstance(r.get("image_path"), str) and isinstance(r.get("image_url"), str)}
    prev = (day - dt.timedelta(days=1)).isoformat()
    originals = db.select("content_posts", "image_path,buffer_link",
                          {"platform": "eq.x", "post_date": f"eq.{prev}", "slot": "eq.picks"})
    originals = originals.to_dict("records") if len(originals) else []
    out = {"created": 0, "edited": 0, "failed": 0}
    studio_ok = studio_allowed(day, rows) if any(r.get("slot") == "studio" for r in rows) else None
    for r in rows:
        r = {k: (None if v != v else v) if isinstance(v, float) else v for k, v in r.items()}   # NaN -> None
        if r.get("posted_at") or r.get("buffer_status") in ("deleted", "sent", "sending"):
            continue                             # posted by hand, removed in Buffer, or already out
        if r.get("slot") == "studio" and r.get("name") != studio_ok:
            if r.get("buffer_id") and r.get("buffer_status") in OPEN:
                discard(r["buffer_id"], r.get("buffer_status"))
            if r.get("buffer_status") != "blocked":
                _save(r, {"buffer_status": "blocked", "buffer_error": "X Studio: max 1 post a day (user 2026-12-12)",
                          "image_url": r.get("image_url")})
            continue
        if blocked(r):
            print(f"buffer: {r['platform']} {r['slot']}/{r['name']} dropped: running-record post (banned 2026-12-04)")
            if r.get("buffer_id") and r.get("buffer_status") in OPEN:
                discard(r["buffer_id"], r.get("buffer_status"))
            if r.get("buffer_status") != "blocked":
                _save(r, {"buffer_status": "blocked", "buffer_error": "running-record post (user ban 2026-12-04)",
                          "image_url": r.get("image_url")})
            continue
        try:
            if r.get("buffer_id") and r.get("buffer_body") == r["body"]:
                continue
            img = public_image(r, known)
            quote = quote_for(r, originals) if (r.get("platform") or "x") == "x" else None
            vid = None
            if r.get("platform") == "instagram" or (isinstance(r.get("card"), dict) and r["card"].get("video")):
                try:
                    vid = public_reel(r, known)
                except Exception as e:           # noqa: BLE001 - the carousel / card is the fallback
                    print(f"buffer: video copy failed, posting the image: {e}")
            urls = public_slides(r, known) if slides(r) and not vid else None
            if r.get("platform") == "instagram" and not (img or urls or vid):
                continue                         # Instagram needs an image or a video
            if urls:
                r["card"] = {**r["card"], "urls": urls}
            if vid:
                r["card"] = {**r["card"], **vid}
            inp = post_input(r, img, quote, images=urls, video=vid)
            if r.get("buffer_id"):
                if r.get("buffer_status") not in OPEN:
                    continue
                inp = edit_input(r["buffer_id"], inp)
                res = gql(EDIT, {"i": inp})["editPost"]
                key = "edited"
            else:
                check_input(inp)
                res = gql(CREATE, {"i": inp})["createPost"]
                key = "created"
            if res.get("__typename") == "LimitReachedError" and inp.get("saveToDraft") is False:
                inp["saveToDraft"] = True                # 10 scheduled at once (free plan): keep it as a draft
                edit = key == "edited"
                res = gql(EDIT if edit else CREATE, {"i": inp})["editPost" if edit else "createPost"]
                if res.get("__typename") == "PostActionSuccess":
                    _flag_failure(f"Buffer scheduled limit: {r['slot']}/{r['name']} saved as a DRAFT, approve it by hand")
            if res.get("__typename") != "PostActionSuccess":
                raise RuntimeError(f"{res.get('__typename')}: {res.get('message', '')[:200]}")
            _save(r, {**_post_fields(res["post"]), "buffer_body": r["body"], "image_url": img,
                      **({"card": r["card"]} if urls or vid else {})})
            out[key] += 1
        except Exception as e:                   # noqa: BLE001 - one bad post never blocks the others
            out["failed"] += 1
            print(f"buffer: {r['slot']}/{r['name']} failed: {e}")
            try:
                _save(r, {"buffer_error": str(e)[:500], "image_url": r.get("image_url")})
            except Exception:                    # noqa: BLE001
                pass
    return out


def discard(buffer_id: str, status: str | None) -> None:
    """A rebuilt slot dropped this post: remove it from Buffer if it hasn't gone out."""
    if status in OPEN or status is None:
        res = gql(DELETE, {"i": {"id": buffer_id}})["deletePost"]
        print(f"buffer: removed dropped post {buffer_id} ({res.get('__typename')})")


def _flag_failure(msg: str) -> None:
    """Never raises, but leaves a marker: content.yml's last step fails the run on it (GitHub emails the user), and
    the next picks / buffer run retries every post without a buffer_id."""
    print(f"::error title=Buffer::{msg}")
    try:
        os.makedirs(os.path.dirname(FAILED_FILE), exist_ok=True)
        with open(FAILED_FILE, "a", encoding="utf-8") as f:
            f.write(msg + "\n")
    except OSError:
        pass


def run(day: dt.date) -> int:
    """Sync, then push; never raises (Buffer trouble must not block the content jobs). Returns the failure count."""
    if not enabled():
        _flag_failure("BUFFER_API_KEY not set; posts were not sent to Buffer")
        return 1
    try:
        n = sync()
        res = push(day)
        print(f"buffer {'auto' if auto(day) else 'drafts'} {day}: synced {n}, {res}")
    except Exception as e:                       # noqa: BLE001
        _flag_failure(f"Buffer run failed for {day}: {e}"[:400])
        return 1
    if res["failed"]:
        _flag_failure(f"{res['failed']} post(s) for {day} did not reach Buffer (see buffer_error in content_posts)")
    return res["failed"]
