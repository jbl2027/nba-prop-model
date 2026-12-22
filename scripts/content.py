"""Daily marketing content (sql/021, .github/workflows/content.yml).

    python -m scripts.content shortlist [--date D]                      candidates + red flags (for the morning agent)
    python -m scripts.content picks [--date D] [--picks-file F] [--store local|supabase] [--force]
    python -m scripts.content results [--date D] [--store ...]          D = the slate being graded (default yesterday ET)
    python -m scripts.content cleanup                                   delete posts + images older than KEEP_DAYS
    python -m scripts.content buffer [--date D]                         X Studio cards + every X post -> Buffer drafts

picks: POTD card, one card per highlighted prop, the alt-line parlay, captions per platform (no Instagram); on X one post
per pick (bold headline, bullets, call to action, hashtags) plus a question post, each with a suggested ET time.
results: also the morning model cheat sheet (slot `sheet`) and "cashed" X recaps for yesterday's winning picks. The picks file
(written by the morning agent) chooses {"potd": key, "props": [keys], "parlay": [keys], "notes": {key: why}} with
key = "<player_key>|<market>|<side>"; without one the rules-only default_selection is used. Picks are recorded in
content_picks (before tip, never overwritten) and graded by `results`, so the posted record can't be cherry-picked.
Images: Supabase Storage bucket `content` (private, admins read), deleted after KEEP_DAYS. Local: data/content/<date>/.
X posts also go to Buffer as drafts after results / picks / buffer runs (nbaprops/content/buffer.py, sql/039); their
cards are copied to the public bucket `content-x` for Buffer. Reddit stays on the Content page.
"""
from __future__ import annotations

import argparse
import datetime as dt
import json
import re
import sys
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from zoneinfo import ZoneInfo

import pandas as pd

from nbaprops import db
from nbaprops.content import buffer, captions, cards, parlay as altp, reel, reels_daily, social, xposts
from nbaprops.content.picks import (MARKET_LABEL, build_candidates, pool, default_selection, grade, key_absences, pick_key,
                                    units)

ET = ZoneInfo("America/New_York")
ROOT = Path(__file__).resolve().parents[1]
BUCKET = "content"
KEEP_DAYS = 30                          # was 3 until Supabase Pro (2026-10-29)
LATEST_SHORTLIST_ET = dt.time(10, 50)  # after this, shortlist from whatever version is in (morning not required)
# POTD stopped 2026-11-01 (user, after a 1-5 start: "I just want the POTD gone"). The agent still writes the props,
# parlay and X write-ups; it picks no POTD and anything it sends for one is ignored. Flip POTD_ON to bring it back.
POTD_ON = False
AGENT_ON = True
# Reddit break (user 2026-12-21: "taking a break on reddit ... weve been losing too much"): no r/sportsbook posts on the
# Content page from REDDIT_OFF_FROM (props, parlay, weekly, NCAAB comments are built but not stored). Everything else
# (rules, X / Threads / IG, the r/PropPredictor bot, picks recorded + graded) runs as before. To resume: REDDIT_ON =
# True and close the pause in REDDIT_PAUSES with the day before the first posted slate, so the break stays out of the
# posted record.
REDDIT_ON = False
REDDIT_OFF_FROM = dt.date(2026, 12, 22)   # 12/21's NCAAB comment was posted; 12/21's NBA props were not (NOT_POSTED)
AGENT_DEADLINE_ET = dt.time(11, 55)    # picks wait for the agent (runs 10:40 and 11:40 ET) until then, then use rules
SHORTLIST_COLS = ["absences", "key", "player_key", "player_name", "team", "matchup", "tip_utc", "market", "stat_label", "side",
                  "line", "projection", "edge_ratio", "edge_type", "best_play", "tier", "short_price", "model_prob", "book_prob", "proj_min", "l5_min",
                  "season_avg", "season_avg_label",
                  "season_games", "season_hits", "l10_avg", "l10_hits", "l10_n", "book_count", "sb_book", "sb_line",
                  "sb_price", "best_book", "best_line", "best_price", "p_play", "injury_status", "confidence",
                  "teammates_out", "projection_version", "offers", "opponent", "home", "spread", "total", "game_line",
                  "rest_days", "opp_rest_days", "opponent_out", "recent", "clean", "flags"]


def today_et() -> dt.date:
    return dt.datetime.now(ET).date()


def label(day: dt.date) -> str:
    return f"{day.month}/{day.day}"


def morning_ready(day: dt.date) -> bool:
    return db.count("pipeline_runs", target_date=str(day), mode="morning", run_kind="live", status="ok") > 0


def load_candidates(day: dt.date, keep: set[str] | None = None) -> pd.DataFrame:
    edges = db.select("prop_edges_grouped", "*", {"game_date": f"eq.{day}"})
    if edges.empty:
        return pd.DataFrame()
    now = dt.datetime.now(dt.timezone.utc).isoformat()
    edges = edges[edges["tip_utc"] > now]                       # games not started
    proj = db.select("v_projections_latest", "player_key,player_name,team,min,p_play", {"game_date": f"eq.{day}"})
    keys = sorted(pool(edges, keep)["player_key"].dropna().unique())    # flags + marketing leans + recorded picks
    absent = proj[(proj["min"].fillna(0) >= 15) & (proj["p_play"].fillna(1) <= 0.25)]["player_key"].tolist()
    with ThreadPoolExecutor(8) as ex:
        logs = dict(zip(keys, ex.map(lambda k: db.rpc("player_game_log", p_player_key=k), keys)))
        info = dict(zip(absent, ex.map(lambda k: db.rpc("player_info", p_player_key=k), absent)))
    last_game = {k: (v[0]["last_game_date"] if v else None) for k, v in info.items()}
    out_by_team = key_absences(proj, last_game, day)
    cands = build_candidates(day, edges, proj, logs, out_by_team, keep)
    if len(cands):
        cands["stat_label"] = cands["market"].map(MARKET_LABEL)
        cands["key"] = cands.apply(pick_key, axis=1)
        add_game_context(cands, day, out_by_team)
        add_absences(cands, day, proj, last_game)
    return cands


def add_absences(cands: pd.DataFrame, day: dt.date, proj: pd.DataFrame, last_game: dict[str, str | None]) -> None:
    """Every rotation player ruled out today on either team, with straight team games missed (user 2026-11-21: the agent
    wrote "Lively is out" about a player out for a year). status 'new' = first or second game missed (can matter);
    'priced_in' = 3+ games: already in the player's recent games, our projection and the line, never a reason."""
    games = db.select("games", "game_id,game_date,home,away,home_score", {"game_date": f"gte.{day - dt.timedelta(days=400)}"})
    games = games[games["home_score"].notna() & (pd.to_datetime(games["game_date"]).dt.date < day)] if len(games) else games
    out = proj[(proj["min"].fillna(0) >= 15) & (proj["p_play"].fillna(1) <= 0.25)]
    by_team: dict[str, list[dict]] = {}
    for r in out.to_dict("records"):
        lg = last_game.get(r["player_key"])
        t = r["team"]
        tg = games[(games["home"] == t) | (games["away"] == t)] if len(games) else games
        if lg:
            missed = int((pd.to_datetime(tg["game_date"]).dt.date > dt.date.fromisoformat(str(lg)[:10])).sum()) if len(tg) else None
        else:
            missed = None
        status = "new" if missed is not None and missed <= 2 else "priced_in"
        by_team.setdefault(t, []).append({"name": r["player_name"], "games_missed": missed, "last_played": str(lg)[:10] if lg else None,
                                          "status": status})
    cands["absences"] = [
        [{**a, "team": "own"} for a in by_team.get(r["team"], [])] + [{**a, "team": "opponent"} for a in by_team.get(r["opponent"], [])]
        for r in cands.to_dict("records")]


def add_game_context(cands: pd.DataFrame, day: dt.date, out_by_team: dict[str, list[str]]) -> None:
    """Spread / total (last pre-game snapshot), rest days, back-to-backs and who's out on the other side, for the
    agent's write-ups. Best effort: missing context leaves the columns empty."""
    ids = ",".join(sorted(cands["game_id"].astype(str).unique()))
    lines = db.select("game_lines", "game_id,spread_home,total,details,fetched_at_utc", {"game_id": f"in.({ids})"})
    games = db.select("games", "game_id,game_date,home,away,home_score", {"game_date": f"gte.{day - dt.timedelta(days=5)}"})
    today = games[games["game_id"].astype(str).isin(ids.split(","))].set_index("game_id") if len(games) else pd.DataFrame()
    last = {}
    if len(games):
        past = games[(pd.to_datetime(games["game_date"]).dt.date < day) & games["home_score"].notna()]
        for t in set(past["home"]) | set(past["away"]):
            d = past.loc[(past["home"] == t) | (past["away"] == t), "game_date"].max()
            last[t] = dt.date.fromisoformat(str(d)[:10])
    ln = lines.sort_values("fetched_at_utc").drop_duplicates("game_id", keep="last").set_index("game_id") if len(lines) else None

    def ctx(r):
        out = {"opponent_out": [n for n in out_by_team.get(r["opponent"], [])], "spread": None, "total": None,
               "game_line": None, "home": None, "rest_days": None, "opp_rest_days": None}
        gid = str(r["game_id"])
        if ln is not None and gid in ln.index:
            g = ln.loc[gid]
            if pd.notna(g["spread_home"]) and len(today) and gid in today.index:
                home = today.at[gid, "home"]
                out["spread"] = float(g["spread_home"]) * (1 if r["team"] == home else -1)
            out["total"] = float(g["total"]) if pd.notna(g["total"]) else None
            out["game_line"] = g["details"]
        if len(today) and gid in today.index:
            out["home"] = bool(today.at[gid, "home"] == r["team"])
        for k, t in (("rest_days", r["team"]), ("opp_rest_days", r["opponent"])):
            if t in last:
                out[k] = (day - last[t]).days - 1          # 0 = back-to-back
        return pd.Series(out)

    extra = cands.apply(ctx, axis=1)
    for c in extra.columns:
        cands[c] = extra[c]


def load_alts(game_ids) -> pd.DataFrame:
    """Each key's latest alt-line ladder for these games (sql/025 prop_alt_lines_last); empty before 025."""
    ids = sorted({str(g) for g in game_ids})
    if not ids or not db.exists("prop_alt_lines_last"):
        return pd.DataFrame()
    return db.select("prop_alt_lines_last", "*", {"game_id": f"in.({','.join(ids)})", "kind": "eq.milestone"})


def alt_parlay(cands: pd.DataFrame) -> dict | None:
    try:
        return altp.build(cands, load_alts(cands["game_id"])) if len(cands) else None
    except Exception as e:                        # never blocks the shortlist / picks
        print(f"alt parlay skipped: {e}")
        return None


def parlay_line(ap: dict | None) -> str:
    if not ap:
        return "none"
    legs = ", ".join(f"{x['player_name']} {x['rung']} {x['stat_label']} ({x['price']})" for x in ap["legs"])
    return f"{ap['odds']:+d} {ap['book']}: {legs}"


def out_dir(day: dt.date) -> Path:
    d = ROOT / "data" / "content" / str(day)
    d.mkdir(parents=True, exist_ok=True)
    return d


def cmd_shortlist(day: dt.date, store: str = "local", force: bool = False) -> int:
    if store == "supabase" and not force and not morning_ready(day) and dt.datetime.now(ET).time() < LATEST_SHORTLIST_ET:
        print(f"morning run for {day} not ok yet; retry later")
        return 0
    c = load_candidates(day)
    cols = ["key", "player_name", "matchup", "stat_label", "side", "line", "projection", "edge_ratio", "proj_min",
            "l5_min", "l10_avg", "l10_hits", "l10_n", "book_count", "p_play", "clean", "flags"]
    data = json.loads(c[SHORTLIST_COLS].to_json(orient="records")) if len(c) else []
    path = out_dir(day) / "shortlist.json"
    path.write_text(json.dumps(data, indent=1))
    if len(c):
        with pd.option_context("display.width", 250, "display.max_colwidth", 90, "display.max_rows", 80):
            print(c[cols].head(60).to_string())
    print(f"\n{int(c['clean'].sum()) if len(c) else 0} clean of {len(c)}; written {path}")
    ap = alt_parlay(c)
    (out_dir(day) / "alt_parlay.json").write_text(json.dumps(ap, indent=1, default=str))
    print("alt parlay:", parlay_line(ap))
    if store == "supabase":
        version = c["projection_version"].mode().iat[0] if len(c) else None
        row = {"post_date": str(day), "version": version, "candidates": data, "alt_parlay": ap,
               "created_at": dt.datetime.now(dt.timezone.utc).isoformat()}
        try:
            db.upsert("content_shortlists", pd.DataFrame([row]), "post_date")
        except RuntimeError as e:                # sql/025 (alt_parlay column) not applied yet
            if "alt_parlay" not in str(e):
                raise
            row.pop("alt_parlay")
            db.upsert("content_shortlists", pd.DataFrame([row]), "post_date")
        print("stored shortlist")
        try:                                     # college basketball candidates for the morning agent (sql/056)
            from nbaprops.content import ncaab
            print(f"stored {ncaab.store_shortlist(day)} NCAAB candidates")
        except Exception as e:                   # noqa: BLE001 - never blocks the NBA shortlist
            print(f"NCAAB shortlist skipped: {e}")
    return 0


def agent_selection(day: dt.date) -> dict | None:
    rows = db.select("content_selections", "selection", {"post_date": f"eq.{day}"}) if db.exists("content_selections")         else pd.DataFrame()
    if rows.empty:
        return None
    sel = rows.iat[0, 0]
    return json.loads(sel) if isinstance(sel, str) else sel


def reconcile(sel: dict, cands: pd.DataFrame) -> dict:
    """Keep the agent's keys still on the board (a line can move or a game can start after the shortlist); fill gaps
    from the rules-only selection."""
    have = set(cands["key"])
    rules = default_selection(cands)
    out = {"notes": sel.get("notes") or {}}
    out["potd"] = sel.get("potd") if sel.get("potd") in have else rules["potd"]
    out["props"] = [k for k in sel.get("props", []) if k in have] or rules["props"]
    dropped = [k for k in [sel.get("potd") if POTD_ON else None, *sel.get("props", [])]   # parlay: built by code
               if k and k not in have]
    if dropped:
        print(f"agent picks no longer on the board, replaced/dropped: {dropped}; template text used")
    else:
        out["copy"] = sel.get("copy")          # the agent's post text only fits its own picks
    return out


def record(rec: list[dict]) -> dict:
    df = pd.DataFrame(rec)
    if df.empty:
        return {"wins": 0, "losses": 0, "pushes": 0, "units": 0.0, "streak": ""}
    g = df[df["result"].isin(["win", "loss", "push"])].sort_values(["pick_date", "tip_utc"])
    streak, last = 0, None
    for r in reversed(g["result"].tolist()):
        if r == "push":
            continue
        if last is None or r == last:
            streak, last = streak + 1, r
        else:
            break
    return {"wins": int((g["result"] == "win").sum()), "losses": int((g["result"] == "loss").sum()),
            "pushes": int((g["result"] == "push").sum()), "units": float(g["units"].fillna(0).sum()),
            "streak": f"{'W' if last == 'win' else 'L'}{streak}" if last else ""}


def store_posts(day: dt.date, slot: str, posts: list[dict], images: dict[str, Path], store: str) -> None:
    if not REDDIT_ON and day >= REDDIT_OFF_FROM and any(p["platform"] == "reddit" for p in posts):
        print(f"Reddit break: {sum(p['platform'] == 'reddit' for p in posts)} Reddit post(s) not stored (REDDIT_ON)")
        posts = [p for p in posts if p["platform"] != "reddit"]
    posts = [{**p, "title": captions.finalize(p.get("title"), p["platform"], p["name"]),
              "body": captions.finalize(p["body"], p["platform"], p["name"])} for p in posts]
    posts += [social.threads_post(p) for p in posts if p["platform"] == "x"]     # Threads mirrors X (2026-11-16)
    d = out_dir(day)
    (d / f"posts_{slot}.json").write_text(json.dumps(posts, indent=1, ensure_ascii=False), encoding="utf-8")
    md = [f"# {slot} {day}\n"]
    for p in posts:
        md.append(f"\n## {p['name']} · {p['platform']}" + (f" · post {p['post_at']}" if p.get("post_at") else "") + "\n")
        if p.get("image"):
            md.append(f"![{p['image']}]({p['image']})\n")
        if p.get("title"):
            md.append(f"**Title:** {p['title']}\n")
        md.append(f"\n```\n{p['body']}\n```\n")
    (d / f"posts_{slot}.md").write_text("".join(md), encoding="utf-8")
    if store != "supabase":
        print(f"local only: {d}")
        return
    rows = []
    for i, p in enumerate(posts):
        path = p.get("image_path")              # recaps reuse an earlier day's stored card
        if p.get("image"):
            path = f"{day}/{slot}-{p['image']}"
            if p["image"] in images:
                db.storage_put(BUCKET, path, images[p["image"]].read_bytes(), "image/png")
                images.pop(p["image"])            # upload each image once
        row = {"post_date": str(day), "slot": slot, "name": p["name"], "platform": p["platform"],
               "title": p.get("title"), "body": p["body"], "image_path": path, "sort": i, "post_at": p.get("post_at")}
        if p.get("slides"):                      # Instagram carousel: every slide's private path (social.py)
            sl = []
            for n in p["slides"]:
                if n in images:
                    db.storage_put(BUCKET, f"{day}/{slot}-{n}", images[n].read_bytes(), "image/png")
                    images.pop(n)
                sl.append(f"{day}/{slot}-{n}")
            row["card"] = {"slides": sl}
        if p.get("video"):                       # Instagram Reel (reel.py): the MP4 + its cover frame
            vp, tp = f"{day}/{slot}-{p['video']}", f"{day}/{slot}-{p['thumb']}"
            db.storage_put(BUCKET, vp, (out_dir(day) / p["video"]).read_bytes(), "video/mp4")
            if p["thumb"] in images:
                db.storage_put(BUCKET, tp, images[p["thumb"]].read_bytes(), "image/png")
                images.pop(p["thumb"])
            row["card"] = {**row.get("card", {}), "video": vp, "thumb": tp}
        rows.append(row)
    try:                                         # keep the Content page's "posted" checkboxes across a rebuild (sql/026)
        old = db.select("content_posts", "name,platform,posted_at", {"post_date": f"eq.{day}", "slot": f"eq.{slot}"})
        done = {(r["name"], r["platform"]): r["posted_at"] for r in old.to_dict("records") if r.get("posted_at")}
        for r in rows:
            if (r["name"], r["platform"]) in done:
                r["posted_at"] = done[(r["name"], r["platform"])]
    except Exception:                            # noqa: BLE001 - before sql/026
        pass
    carry_buffer(day, slot, rows)
    db.delete("content_posts", {"post_date": f"eq.{day}", "slot": f"eq.{slot}"})
    extra = [r for r in rows if r["platform"] in ("threads", "instagram")]
    rows = [r for r in rows if r["platform"] not in ("threads", "instagram")]
    stored = []
    for plat in ("threads", "instagram"):      # Threads / Instagram never block the Reddit and X posts
        part = [r for r in extra if r["platform"] == plat]
        if not part:
            continue
        try:
            db.upsert("content_posts", pd.DataFrame(part), "post_date,slot,name,platform")
            stored += part
        except Exception as e:                   # noqa: BLE001 - e.g. sql/041 (platform 'threads') not run yet
            buffer._flag_failure(f"{plat} posts for {day} {slot} not stored: {e}"[:400])
    extra = stored
    try:
        db.upsert("content_posts", pd.DataFrame(rows), "post_date,slot,name,platform")
    except RuntimeError as e:                    # sql/023 (post_at column) not applied yet
        if "post_at" not in str(e):
            raise
        print("content_posts.post_at missing (run sql/023); stored without posting times")
        db.upsert("content_posts", pd.DataFrame(rows).drop(columns="post_at"), "post_date,slot,name,platform")
    print(f"stored {len(rows)} posts (+{len(extra)} Threads/Instagram) for {day} {slot}")


def carry_buffer(day: dt.date, slot: str, rows: list[dict]) -> None:
    """A rebuilt slot keeps each X post's Buffer state (sql/039: one Buffer post per row, edited if the text changed);
    a post the rebuild dropped is removed from Buffer unless it already went out."""
    try:
        old = db.select("content_posts", "name,platform," + ",".join(buffer.COLS),
                        {"post_date": f"eq.{day}", "slot": f"eq.{slot}", "buffer_id": "not.is.null"})
    except Exception:                            # noqa: BLE001 - before sql/039
        return
    if old.empty:
        return
    old = {(r["name"], r["platform"]): {k: (None if isinstance(v, float) and v != v else v) for k, v in r.items()}
           for r in old.to_dict("records")}
    keep = set()
    for r in rows:
        o = old.get((r["name"], r["platform"]))
        if o:
            keep.add((r["name"], r["platform"]))
            # not image_url: the rebuild re-rendered the cards, so the public copy is made again (2026-11-23: a rebuild
            # kept the old pick cards in Buffer under the new captions)
            r.update({k: o[k] for k in buffer.COLS if k != "image_url"})
    for k, o in old.items():
        if k not in keep and buffer.enabled():
            try:
                buffer.discard(o["buffer_id"], o.get("buffer_status"))
            except Exception as e:               # noqa: BLE001
                print(f"buffer: could not remove {k}: {e}")


def push_buffer(day: dt.date, store: str) -> None:
    if store == "supabase":
        buffer.run(day)


def cmd_picks(day: dt.date, picks_file: str | None, store: str, force: bool) -> int:
    now_et = dt.datetime.now(ET)
    sel = json.loads(Path(picks_file).read_text()) if picks_file else None
    if store == "supabase" and not force:
        if db.count("content_picks", pick_date=str(day)) > 0:
            print(f"picks for {day} already recorded; nothing to do (use --force to rebuild posts)")
            return 0
    if sel is None and store == "supabase" and AGENT_ON:
        sel = agent_selection(day)
        if sel is None and not force and now_et.time() < AGENT_DEADLINE_ET:
            print(f"no agent selection for {day} yet; waiting until {AGENT_DEADLINE_ET:%H:%M} ET, then rules")
            return 0
    keep = set()
    if store == "supabase" and db.exists("content_picks"):      # a rebuild keeps today's recorded picks on the board
        r = db.select("content_picks", "player_key,market,side", {"pick_date": f"eq.{day}", "kind": "in.(potd,prop)"})
        keep = {f"{x['player_key']}|{x['market']}|{x['side']}" for x in r.to_dict("records")} if len(r) else set()
    cands = load_candidates(day, keep)
    if cands.empty:
        print("no candidates (no slate, or every game started)")
        return 0
    chosen_by = "agent" if sel else "rules"
    sel = reconcile(sel, cands) if sel else default_selection(cands)
    notes = sel.get("notes") or {}
    by_key = {r["key"]: r for r in cands.to_dict("records")}
    potd = by_key.get(sel.get("potd")) if sel.get("potd") and POTD_ON else None
    props = [by_key[k] for k in sel.get("props", [])]
    ap = alt_parlay(cands)

    rec_rows = (db.select("content_picks", "*", {"kind": "eq.potd"}).to_dict("records")
                if db.exists("content_picks") else [])
    potd_rec = record(rec_rows)
    props_line = props_record_line(day)
    d, lab = out_dir(day), label(day)
    tips = pd.to_datetime(cands["tip_utc"], utc=True)
    when = xposts.pick_schedule(day, now_et, tips.min().tz_convert(ET).to_pydatetime(), len(props))
    images, posts = {}, []
    if potd:
        img = "potd.png"
        # no chips on the POTD card (user: no record or "POTD" label in the corner)
        images[img] = cards.render(cards.player_card(potd, None, None, notes.get(potd["key"])), d / img)
        cp = captions.potd(potd, potd_rec, lab, notes.get(potd["key"]))
        posts += [{"name": "potd", "platform": "reddit", "title": cp["reddit_title"], "body": cp["reddit"], "image": img,
                   "post_at": when["potd"]}]
    prop_imgs = []
    if props:
        for c in props:
            img = card_name(c)
            prop_imgs.append(img)
            images[img] = cards.render(cards.player_card(c, "MODEL PICK", lab, notes.get(c["key"])), d / img)
        cp = captions.props(props, notes, lab, props_line)
        posts += [{"name": "props", "platform": "reddit", "body": cp["reddit"], "image": prop_imgs[0],
                   "post_at": when["question"]}]
    head = captions.potd_header(potd, potd_rec, lab) if potd else None
    copy = sel.get("copy") or {}
    posts = captions.apply_copy(posts, copy, potd_rec, props_line, head)
    footer = props_footer()
    if footer:          # after the last prop, on the template and the agent's copy alike (user 2026-11-12)
        posts = [{**p, "body": f"{p['body'].rstrip()}\n\n{footer}"} if p["name"] == "props" and p["platform"] == "reddit"
                 else p for p in posts]
    if ap:
        posts += parlay_posts(day, ap, copy, images, when["parlay"])
    rec = (f"{potd_rec['wins']}-{potd_rec['losses']}" + (f"-{potd_rec['pushes']}" if potd_rec["pushes"] else "")
           if potd_rec["wins"] + potd_rec["losses"] else None)        # no units (user, 2026-10-28)
    posts += x_pick_posts(day, potd, props, prop_imgs, copy, when, cands["game_id"].nunique(), rec)
    try:
        posts += ig_pick_posts(day, props, prop_imgs, ap, images, when, store)
    except Exception as e:                       # noqa: BLE001 - never blocks the picks
        print(f"instagram carousel failed: {e}")
    posts.sort(key=lambda p: clock_key(p.get("post_at")))
    if store == "supabase":
        recorded = dt.datetime.now(dt.timezone.utc).isoformat()
        rows = []
        for kind, cs in (("potd", [potd] if potd else []), ("prop", props)):
            for c in cs:
                book = c.get("sb_book") or c.get("best_book")
                use_sb = bool(c.get("sb_book")) and kind != "parlay"
                rows.append({"pick_date": str(day), "kind": kind, "player_key": c["player_key"],
                             "player_name": c["player_name"], "game_id": c["game_id"], "tip_utc": c["tip_utc"],
                             "market": c["market"], "side": c["side"],
                             "line": c["sb_line"] if use_sb else c["best_line"],
                             "price": c["sb_price"] if use_sb else c["best_price"],
                             "book": book if use_sb else c["best_book"], "projection": c["projection"],
                             "proj_version": c["projection_version"], "note": notes.get(c["key"]),
                             "chosen_by": chosen_by, "recorded_at": recorded})
        for x in (ap or {}).get("legs", []):      # alt-line legs: graded as over the rung (N+ = over N - 0.5)
            rows.append({"pick_date": str(day), "kind": "parlay", "player_key": x["player_key"],
                         "player_name": x["player_name"], "game_id": x["game_id"], "tip_utc": x["tip_utc"],
                         "market": x["market"], "side": "over", "line": x["alt_line"], "price": x["price"],
                         "book": ap["book"], "projection": x["projection"], "proj_version": x["projection_version"],
                         "note": f"alt parlay {ap['odds']:+d}", "chosen_by": "rules", "recorded_at": recorded})
        db.insert_ignore("content_picks", pd.DataFrame(rows), "pick_date,kind,player_key,market")
    store_posts(day, "picks", posts, images, store)
    print(f"{chosen_by} picks: POTD {potd['key'] if potd else None}; {len(props)} props; alt parlay {parlay_line(ap)}")
    if store == "supabase":
        try:
            studio_cards(day)                    # X Studio posts already in get their graphics too
        except Exception as e:                   # noqa: BLE001 - never blocks the picks
            print(f"studio cards failed: {e}")
    push_buffer(day, store)
    sub_bot(store, "after_picks", day)
    return 0


def parlay_posts(day: dt.date, ap: dict, copy: dict, images: dict, post_at: str) -> list[dict]:
    """Reddit (r/sportsbook Parlay of the Day thread: bold info block + write-up) and X posts for the alt parlay. The
    agent's copy.parlay.reddit is used only if the legs are the ones it saw in the shortlist (prices may move)."""
    img = "parlay.png"
    images[img] = cards.render(cards.alt_parlay_card(ap, label(day)), out_dir(day) / img)
    rows = (db.select("content_picks", "pick_date,kind,result", {"kind": "eq.parlay"})
            if db.exists("content_picks") else pd.DataFrame())
    rec = altp.record(rows)
    cp = captions.parlay(ap, rec, label(day))
    reddit, seen = cp["reddit"], None
    try:
        s = db.select("content_shortlists", "alt_parlay", {"post_date": f"eq.{day}"})
        seen = s.iat[0, 0] if len(s) else None
        seen = json.loads(seen) if isinstance(seen, str) else seen
    except Exception:                             # noqa: BLE001 - before sql/025
        seen = None
    text = agent_text((copy.get("parlay") or {}).get("reddit"), "reddit")
    agent = bool(text) and altp.signature(seen if isinstance(seen, dict) else None) == altp.signature(ap)
    if agent:
        keys = captions.PARLAY_KEYS + tuple(captions.bold(k) for k in captions.PARLAY_KEYS)
        body = [ln for ln in text.strip().splitlines() if not ln.lstrip("*").startswith(keys)]
        reddit = captions.parlay_header(ap, rec, label(day)) + "\n\n" + "\n".join(body).strip()
    return [{"name": "parlay", "platform": "reddit", "body": reddit, "image": img, "post_at": post_at,
             **({"written_by": "agent"} if agent else {})},
            {"name": "parlay", "platform": "x", "body": xposts.parlay_post(cp["x"], day), "image": img,
             "post_at": post_at}]


def season_row() -> dict | None:
    """The record posts may cite: live edges since the model upgrade, else the labelled backtest (captions.marketing_record)."""
    s = db.select("v_public_summary", "*")
    return captions.marketing_record(s.to_dict("records")) if len(s) else None


def season_slide(images: dict, day: dt.date) -> str | None:
    """Last carousel slide: the season record card (cards.season_card_spec)."""
    spec = cards.season_card_spec(season_row())
    if spec is None:
        return None
    spec["note"] = "Every pick graded in public · link in bio"
    img = "ig-season.png"
    images[img] = cards.render(cards.studio_card(spec, label(day)), out_dir(day) / img)
    return img


def ig_pick_posts(day: dt.date, props: list[dict], prop_imgs: list[str], ap: dict | None, images: dict,
                  when: dict[str, str], store: str = "local") -> list[dict]:
    """Instagram for the slate (2026-12-14, user): the picks are STORIES (each pick card + the parlay card, 9:16, at
    their X times), and the feed gets the daily data Reels (reels_daily: "We simulated it 10,000 times" ~11:30 and
    "Over or under?" ~2 PM). The old picks slideshow Reel is retired (reel_video stays for reference)."""
    out = []
    names = list(prop_imgs) + (["parlay.png"] if ap else [])
    for k, n in enumerate(names):
        if n not in images:
            continue
        t = when.get(f"x_prop_{k + 1}") if n != "parlay.png" else when.get("parlay")
        st = story_image(images, f"story-pick-{k + 1}.png", images[n].read_bytes(), day)
        if st:
            out.append({"name": f"ig_story_pick_{k + 1}", "platform": "instagram", "body": social.story_text("pick"),
                        "image": st, "post_at": t or when.get("parlay")})
    out += reel_posts(reels_daily.picks_reels(day, out_dir(day), at_least), images)
    return out


def reel_posts(posts: list[dict], images: dict) -> list[dict]:
    """reels_daily rows -> store_posts rows (the cover frame uploads with the images)."""
    for p in posts:
        images[p["image"]] = p.pop("_cover")
    return posts


def reel_video(day: dt.date, names: list[str], images: dict, store: str) -> str | None:
    """The carousel slides as a 9:16 MP4 (reel.py); frame 0 = the Reel cover. None on any failure (carousel instead)."""
    try:
        frames = []
        for k, n in enumerate(names):
            f = f"ig-reel-{k}.png"
            p = cards.render(cards.story_frame(images[n].read_bytes()), out_dir(day) / f, cards.STORY_W, cards.STORY_H)
            frames.append(p)
            if k == 0:
                images[f] = p                    # uploaded with the post (Buffer's Reel cover)
        reel.make_reel(frames, out_dir(day) / "ig-reel.mp4", day, store)
        print(f"instagram reel: {len(frames)} frames, {reel.total_sec(len(frames))} s")
        return "ig-reel.mp4"
    except Exception as e:                       # noqa: BLE001 - never blocks the picks
        print(f"instagram reel failed, posting the carousel: {e}")
        return None


def card_name(c: dict) -> str:
    """Card file per pick; the key in the name lets the next morning's "cashed" recap find it."""
    return f"prop-{c['player_key']}-{c['market']}.png".replace(":", "_")


def clock_key(t: str | None) -> int:
    """'11:45 AM' -> minutes after midnight (no time sorts last)."""
    if not t:
        return 24 * 60
    hm, ap = t.split()
    h, m = map(int, hm.split(":"))
    return (h % 12 + (12 if ap == "PM" else 0)) * 60 + m


def agent_text(text, platform: str = "x") -> str | None:
    if not isinstance(text, str) or not text.strip():
        return None
    text = captions.scrub_sources(text)
    return text if captions.check_copy(text, platform) is None else None


def x_pick_posts(day: dt.date, potd: dict | None, props: list[dict], prop_imgs: list[str], copy: dict,
                 when: dict[str, str], n_games: int, potd_record: str | None = None) -> list[dict]:
    """X after the 2026-10-28 reboot: one post per pick (the agent's bullets in copy.potd.x / copy.props.x_thread,
    else template bullets), spread through the day."""
    out = []
    agent = {"written_by": "agent"}
    if potd:
        b = agent_text((copy.get("potd") or {}).get("x"))
        out.append({"name": "x_potd", "platform": "x", "body": xposts.pick_post(potd, b, day, 0, True, potd_record),
                    "image": "potd.png", "post_at": when["potd"], **(agent if b else {})})
    thread = (copy.get("props") or {}).get("x_thread") or []
    for i, (c, img) in enumerate(zip(props, prop_imgs), 1):
        b = agent_text(thread[i - 1]) if i <= len(thread) else None
        out.append({"name": f"x_prop_{i}", "platform": "x", "body": xposts.pick_post(c, b, day, i),
                    "image": img, "post_at": when[f"x_prop_{i}"], **(agent if b else {})})
    # no daily question post since 2026-11-11 (user: they got no engagement); X Studio posts replace them (sql/034)
    return out


RECORD_FROM = dt.date(2026, 11, 8)       # Monte Carlo (M8) live: the posted record starts here (user 2026-11-11)
# Slates whose props Reddit post was never posted: left out of the posted record (picks stay recorded and graded).
NOT_POSTED = {dt.date(2026, 12, 11),       # user 2026-12-11: "didnt have time to post ... void it from the record"
              dt.date(2026, 12, 21)}       # user 2026-12-21: only the college comment went up
# Reddit breaks (first day, last day or None = still on break): slates in them are left out of the posted record.
REDDIT_PAUSES = [(dt.date(2026, 12, 22), None)]


def not_posted(d: dt.date) -> bool:
    return d in NOT_POSTED or any(a <= d and (b is None or d <= b) for a, b in REDDIT_PAUSES)


def props_record_line(day: dt.date) -> str | None:
    """'Record since Nov 8: 12-8. Solid day yesterday, went 3-1.' for the daily props post (graded props from
    RECORD_FROM, before `day`)."""
    if not db.exists("content_picks"):
        return None
    rows = db.select("content_picks", "*", {"kind": "eq.prop", "result": "not.is.null",
                                            "and": f"(pick_date.gte.{RECORD_FROM},pick_date.lt.{day})"})
    if not rows.empty:
        rows = rows[~rows["pick_date"].astype(str).str[:10].map(lambda x: not_posted(dt.date.fromisoformat(x)))]
    if rows.empty:
        return None
    last_date = rows["pick_date"].max()
    last = rows[rows["pick_date"] == last_date]
    d = dt.date.fromisoformat(str(last_date)[:10])
    lab = "Last night" if d == day - dt.timedelta(days=1) else f"Last slate ({label(d)})"
    return captions.props_record_line(record(rows.to_dict("records")), record(last.to_dict("records")), lab,
                                      day.toordinal(), since=f"{RECORD_FROM:%b} {RECORD_FROM.day}")


def props_footer() -> str | None:
    """Whole-model record paragraph for the end of the props Reddit post (v_public_summary 'season', as the landing
    page); None if the view can't be read."""
    try:
        s = db.select("v_public_summary", "*")
    except Exception as e:                  # never block the posts over the footer
        print(f"props footer skipped: {e}")
        return None
    return captions.props_footer(captions.marketing_record(s.to_dict("records"))) if len(s) else None


def grade_open(store: str, through: dt.date) -> None:
    """Grade every recorded pick for slates <= `through` that has no result yet."""
    if not db.exists("content_picks"):
        return
    open_ = db.select("content_picks", "*", {"result": "is.null", "pick_date": f"lte.{through}"})
    if open_.empty:
        return
    out = []
    for key, grp in open_.groupby("player_key"):
        log = {g["game_id"]: g for g in db.rpc("player_game_log", p_player_key=key)}
        for r in grp.to_dict("records"):
            g = log.get(r["game_id"])
            if g is None and dt.date.fromisoformat(r["pick_date"]) >= through:
                continue                                    # box score not in yet (or game postponed): next run
            played = bool(g and g["played"])
            actual = float(g[r["market"]]) if played and g.get(r["market"]) is not None else None
            res = grade(r["side"], float(r["line"]), actual, played)
            out.append({**r, "result": res,          # full row: an upsert insert-checks NOT NULL columns
                        "actual": actual, "units": units(res, r["price"]),
                        "graded_at": dt.datetime.now(dt.timezone.utc).isoformat()})
    if out and store == "supabase":
        db.upsert("content_picks", pd.DataFrame(out), "pick_date,kind,player_key,market")
    print(f"graded {len(out)} picks")


def weekly_parts(allp: pd.DataFrame, day: dt.date, s: pd.DataFrame) -> dict | None:
    """Monday recap for the 7 slates ending `day` (Sunday): POTD per day, week records, all flagged edges (7 days)."""
    start = day - dt.timedelta(days=6)
    days, wk_rows, pr_rows = [], [], []
    picks = allp if len(allp) else pd.DataFrame(columns=["pick_date", "kind", "result"])
    for i in range(7):
        d = start + dt.timedelta(days=i)
        rows = picks[picks["pick_date"] == str(d)]
        potd = rows[rows["kind"] == "potd"].to_dict("records")
        p = potd[0] if potd else None
        days.append({"date": str(d), "dow": d.strftime("%a").upper(), "result": p.get("result") if p else None,
                     "player_name": p["player_name"] if p else None,
                     "pick": (f"{p['player_name']} {p['side'].capitalize()} {cards.fmt_num(float(p['line']))} {p['stat_label']}"
                              if p else None)})
        wk_rows += potd
        pr_rows += rows[rows["kind"] == "prop"].to_dict("records")
    site7 = None
    if len(s):
        w = s[s["period"] == "last_7_days"].to_dict("records")
        if w and w[0]["to_date"] == str(day):
            site7 = w[0]
    if not wk_rows and site7 is None:
        return None
    alltime = record(picks[picks["kind"] == "potd"].to_dict("records"))
    season = captions.marketing_record(s.to_dict("records")) if len(s) else None
    live = next(iter(s[s["period"] == "model_live"].to_dict("records")), None) if len(s) else None
    if site7 is not None and live:             # edge rule v2: the full board; say so when the week includes backtest days
        site7 = {**site7, "label": "Edges · last 7 days" + (" (incl. backtest)" if str(site7["from_date"]) < str(live["from_date"]) else "")}
    return {"week_label": f"{label(start)}-{label(day)}", "days": days, "wk": record(wk_rows),
            "props": record(pr_rows), "site7": site7, "alltime": alltime, "season": season}


def at_least(t: dt.time, later_min: int = 0) -> str:
    """Suggested posting time: t today (or 10 minutes from now if the run is late), plus later_min."""
    now = dt.datetime.now(ET)
    when = max(dt.datetime.combine(now.date(), t, ET), now + dt.timedelta(minutes=10))
    when += dt.timedelta(minutes=later_min)
    return xposts.clock(when.replace(minute=(when.minute // 5) * 5))


def cmd_sheet(today: dt.date, store: str) -> None:
    """Morning model cheat sheet (X, ~8:30 AM ET) from the early projections and the first lines."""
    if store == "supabase" and db.count("content_posts", post_date=str(today), slot="sheet") > 0:
        return
    try:
        cands = load_candidates(today)
    except Exception as e:                        # never blocks the results posts
        print(f"cheat sheet skipped: {e}")
        return
    rows, streak_only = xposts.sheet_rows(cands)
    if len(rows) < 3:
        print(f"cheat sheet skipped: {len(rows)} rows")
        return
    img = "sheet.png"
    images = {img: cards.render(cards.sheet_card(rows, label(today), streak_only), out_dir(today) / img)}
    cp = xposts.sheet_post(rows, today, streak_only)
    t = at_least(dt.time(8, 30))
    story = story_image(images, "story-sheet.png", images[img].read_bytes(), today) or img
    store_posts(today, "sheet", [{"name": "sheet", "platform": "x", "body": cp["x"], "image": img, "post_at": t},
                                 {"name": "ig_story", "platform": "instagram", "body": social.story_text("sheet"),
                                  "image": story, "post_at": t}], images, store)


def story_image(images: dict, name: str, card_png: bytes | None, day: dt.date) -> str | None:
    """9:16 Instagram Story version of a card (cards.story_frame); None if it can't be made (the caller falls back)."""
    if not card_png:
        return None
    try:
        images[name] = cards.render(cards.story_frame(card_png), out_dir(day) / name, cards.STORY_W, cards.STORY_H)
        return name
    except Exception as e:                       # noqa: BLE001 - never blocks the X / Threads posts
        print(f"story image {name} failed: {e}")
        return None


MAX_CASHED = 2                           # "cashed" recaps a day incl. the parlay, biggest wins first (user 2026-11-15; was 4 + parlay)


def recap_posts(allp: pd.DataFrame, day: dt.date, images: dict | None = None) -> list[dict]:
    """'Cashed' X posts for the slate's winning POTD and props, with that day's card (quote the original tweet)."""
    if allp.empty:
        return []
    wins = allp[(allp["pick_date"] == str(day)) & (allp["result"] == "win") & allp["kind"].isin(["potd", "prop"])]
    wins = wins.assign(_potd=wins["kind"] != "potd", _u=-pd.to_numeric(wins.get("units"), errors="coerce").fillna(0))
    wins = wins.sort_values(["_potd", "_u"]).drop_duplicates(["player_key", "market"]).head(MAX_CASHED)  # biggest first
    start = 30 if day.weekday() == 6 else 0        # Mondays: after the weekly recap
    stored = db.select("content_posts", "image_path", {"post_date": f"eq.{day}", "slot": "eq.picks"})
    stored = set(stored["image_path"].dropna()) if len(stored) else set()
    out = []
    for i, r in enumerate(wins.to_dict("records")):
        path = f"{day}/picks-{'potd.png' if r['kind'] == 'potd' else card_name(r)}"
        out.append({"name": f"cashed_{i + 1}", "platform": "x", "body": xposts.recap_post(r, today_et(), i),
                    "image_path": path if path in stored else None, "post_at": at_least(dt.time(9, 0), 20 * i + start)})
    legs = allp[(allp["pick_date"] == str(day)) & (allp["kind"] == "parlay")]
    if (len(out) < MAX_CASHED and len(legs) and dt.date.fromisoformat(str(day)[:10]) >= altp.PARLAY_START
            and altp.result(legs) == "win"):
        path = f"{day}/picks-parlay.png"
        out.append({"name": "cashed_parlay", "platform": "x", "body": xposts.parlay_recap(legs.to_dict("records"), today_et()),
                    "image_path": path if path in stored else None, "post_at": at_least(dt.time(9, 0), 20 * len(out) + start)})
    for o in [o for o in out if o.get("image_path")]:   # Instagram Stories: 9:16 frame around the same card
        s = {"name": f"ig_story_{o['name']}", "platform": "instagram", "body": social.story_text("cashed"),
             "post_at": o["post_at"]}
        name = None
        if images is not None:
            try:
                name = story_image(images, f"story-{o['name']}.png", db.storage_get(BUCKET, o["image_path"]), today_et())
            except Exception as e:                     # noqa: BLE001
                print(f"story card for {o['name']} failed: {e}")
        out.append({**s, "image": name} if name else {**s, "image_path": o["image_path"]})
    return out


def cmd_results(day: dt.date, store: str, weekly: bool | None = None) -> int:
    """Grade the slate, build today's cheat sheet, the "cashed" X recaps of the slate's winners and, on Mondays, the
    weekly recap (Reddit + X). No daily results card since 2026-10-30 (user: weekly only); no Instagram."""
    grade_open(store, day)
    try:
        cmd_sheet(today_et(), store)
    except Exception as e:                        # e.g. sql/023 not applied (slot 'sheet'): never blocks the results
        print(f"cheat sheet failed: {e}")
    allp = db.select("content_picks", "*") if db.exists("content_picks") else pd.DataFrame()
    if len(allp):
        allp["stat_label"] = allp["market"].map(MARKET_LABEL)
    d = out_dir(today_et())
    images, posts = {}, []
    # Monday morning (the slate being graded is Sunday's): the weekly recap
    if weekly or (weekly is None and day.weekday() == 6):
        w = weekly_parts(allp, day, db.select("v_public_summary", "*"))
        if w:
            img = "weekly.png"
            images[img] = cards.render(cards.weekly_card(**w, show_potd=POTD_ON), d / img)
            cw = captions.weekly(**w, show_potd=POTD_ON)
            t = at_least(dt.time(9, 0))
            posts += [{"name": "weekly", "platform": "reddit", "title": cw["reddit_title"], "body": cw["reddit"],
                       "image": img, "post_at": t},
                      {"name": "weekly", "platform": "x", "body": cw["x"], "image": img, "post_at": t}]
            last = season_slide(images, today_et())
            posts.append({"name": "ig_weekly", "platform": "instagram", "body": social.weekly_caption(cw["instagram"]),
                          "image": img, "slides": [img] + ([last] if last else []), "post_at": t})
    posts += recap_posts(allp, day, images)
    posts += reel_posts(reels_daily.reveal_reel(day, today_et(), out_dir(today_et()), at_least(dt.time(9, 15))), images)
    if not posts:
        print(f"no results posts for {day} (no winners to recap, not a Monday)")
    else:
        store_posts(today_et(), "results", posts, images, store)
    push_buffer(today_et(), store)               # cheat sheet + cashed + weekly -> Buffer drafts
    sub_bot(store, "morning", today_et())
    return 0


def sub_bot(store: str, step: str, day: dt.date) -> None:
    """r/PropPredictor bot posts (nbaprops/content/subreddit.py, sql/082); never blocks the run they ride on."""
    if store != "supabase":
        return
    try:
        from nbaprops.content import subreddit
        getattr(subreddit, step)(day)
    except Exception as e:                       # noqa: BLE001 - e.g. sql/082 not run yet
        print(f"r/PropPredictor posts ({step}) failed: {e}")


def studio_cards(day: dt.date) -> int:
    """Render a card for each X Studio post without one (sql/039): the agent's `card` spec, else a list card built from
    a post that ranks players with numbers (cards.list_spec_from_text), else the season-numbers card, unless its media
    note says no image."""
    try:
        rows = db.select("content_posts", "*", {"post_date": f"eq.{day}", "slot": "eq.studio", "platform": "eq.x",
                                                "image_path": "is.null"})
    except Exception as e:                       # noqa: BLE001 - before sql/039
        print(f"studio cards skipped: {e}")
        return 0
    n, season = 0, None
    for r in rows.to_dict("records") if len(rows) else []:
        spec = r.get("card") if isinstance(r.get("card"), dict) else None
        if spec is None:
            if re.search(r"\bno (image|media)\b", str(r.get("title") or ""), re.I):
                continue
            spec = cards.list_spec_from_text(r.get("body") or "")      # a ranked-list post without its list card
        if spec is None:
            if season is None:
                season = season_row() or {}
            spec = cards.season_card_spec(season)
            if spec is None:
                continue
        img = f"{r['name']}.png"
        png = cards.render(cards.studio_card(spec, label(day)), out_dir(day) / img)
        path = f"{day}/studio-{img}"
        db.storage_put(BUCKET, path, png.read_bytes(), "image/png")
        db.update("content_posts", {"post_date": f"eq.{day}", "slot": "eq.studio", "name": f"eq.{r['name']}",
                                    "platform": "eq.x"}, {"image_path": path, "image_url": None, "buffer_body": None})
        n += 1
    print(f"studio cards: {n} rendered")
    return n


def _ncaab_auto(cands: list[dict]) -> list[dict]:
    """The automatic screen (no research): eligible value plays, best EV first, with the template note."""
    from nbaprops.content import ncaab
    out = []
    for c in cands:
        why = ncaab.screen(c)
        print(f"ncaab {c['label']:28s} EV {100 * (c['ev'] or 0):5.1f}%  move {c['move']}  {'SKIP: ' + why if why else 'ok'}")
        if not why:
            out.append({**c, "note": ncaab.auto_note(c)})
    return ncaab.keep_one_big(out)


def cmd_ncaab(day: dt.date, picks_file: str | None, store: str, force: bool) -> int:
    """College basketball posts (2026-11-21, user; nbaprops/content/ncaab.py): 1-2 value plays on a logo card for X /
    Threads / Instagram (Buffer) and 1-4 for the r/sportsbook daily NCAAB thread (Content page). Built once a day
    (a hand-researched --picks-file day is never overwritten by the automatic run)."""
    from nbaprops.content import ncaab
    if store == "supabase" and not force and not picks_file:
        done = db.select("content_posts", "name", {"post_date": f"eq.{day}", "slot": "eq.ncaab"})
        if len(done):
            print(f"ncaab posts for {day} already built")
            return 0
    cands = ncaab.candidates(day)
    if picks_file:                               # [{game_id, market, note, reddit?, card_note?, card?}]
        want = json.loads(Path(picks_file).read_text(encoding="utf-8"))
        chosen = []
        for w in want:
            c = next((c for c in cands if c["game_id"] == str(w["game_id"]) and c["market"] == w["market"]), None)
            if c is None:
                print(f"ncaab: {w['game_id']} {w['market']} is not a value play now, skipped")
                continue
            chosen.append({**c, **{k: v for k, v in w.items() if k in ("note", "reddit", "card_note", "card")}})
        intro = next((w.get("intro") for w in want if w.get("intro")), None)
    elif store == "supabase" and (sel := _ncaab_selection(day)) is not None:   # the morning agent's researched picks
        by_key = {ncaab.key(c): c for c in cands}
        chosen, intro = [], sel.get("intro")
        for p in sel.get("picks") or []:
            c = by_key.get(p.get("key"))
            if c is not None and c["market"] == "total" and not ncaab.TOTALS_ON:
                print(f"ncaab: agent pick {p.get('key')} is a total (paused), skipped")
                continue
            if c is None:
                print(f"ncaab: agent pick {p.get('key')} is no longer a value play, skipped")
                continue
            chosen.append({**c, **{k: p[k] for k in ("note", "reddit", "card_note", "card") if p.get(k) not in (None, "")}})
        if not chosen:                           # user 2026-11-22: a college post every day, out with the NBA post
            print(f"ncaab: no agent pick left ({sel.get('passed') or 'its picks are no longer value plays'}); "
                  "posting the automatic screen's top plays instead")
            chosen, intro = _ncaab_auto(cands)[:2], None
    else:
        chosen, intro = _ncaab_auto(cands)[:4], None
    chosen = ncaab.keep_one_big(chosen)
    if not chosen:
        print(f"no NCAAB plays pass the automatic screen for {day}")
        return 0
    # card: true picks first, then the rest, up to 2 (user 2026-12-11: the card showed 1 of the 2 picks when the agent
    # marked only one; was "only card: true picks")
    on_card = sorted(chosen, key=lambda c: not c.get("card"))[:2]
    images = {"ncaab.png": cards.render(ncaab.card(on_card, label(day)), out_dir(day) / "ncaab.png")}
    first_tip = min(c["tip"] for c in on_card).astimezone(ET)
    post_t = min(dt.time(11, 30), (first_tip - dt.timedelta(minutes=75)).time())
    # night-before run (sql/065): X / Threads / IG still go out the next morning; at_least() only applies to today
    when = at_least(post_t) if day <= today_et() else xposts.clock(dt.datetime.combine(day, post_t))
    posts = [{"name": "ncaab_x", "platform": "x", "body": ncaab.x_text(on_card), "image": "ncaab.png", "post_at": when},
             {"name": "ig_ncaab", "platform": "instagram", "body": ncaab.ig_text(on_card), "image": "ncaab.png", "post_at": when},
             {"name": "ncaab_reddit", "platform": "reddit", "title": f"NCAAB daily thread · {label(day)}",
              "body": ncaab.reddit_text(chosen, intro), "image": "ncaab.png"}]      # same card, downloadable on the Content page
    store_posts(day, "ncaab", posts, images, store)
    push_buffer(day, store)
    if store == "supabase":                      # the college part of tomorrow's / today's r/PropPredictor Daily Highlights
        try:
            from nbaprops.content import subreddit
            subreddit.stash_cbb(day, chosen, (out_dir(day) / "ncaab.png").read_bytes())
        except Exception as e:                   # noqa: BLE001 - e.g. sql/082 not run yet
            print(f"r/PropPredictor college part failed: {e}")
    return 0


def cmd_ncaab_night(day: dt.date, store: str) -> int:
    """Night before (2026-11-28, user: openers are softest early): store `day`'s NCAAB shortlist for the night agent;
    content.yml then runs the agent and `ncaab` builds the posts (Reddit comment for the thread that opens ~9:30 PM ET)."""
    from nbaprops.content import ncaab
    if store != "supabase":
        rows = ncaab.shortlist(day)
        print(json.dumps(rows, default=str, indent=1)[:4000])
        return 0
    print(f"stored {ncaab.store_shortlist(day)} NCAAB candidates for {day}")
    return 0


def _ncaab_selection(day: dt.date) -> dict | None:
    try:
        from nbaprops.content import ncaab
        return ncaab.selection(day)
    except Exception as e:                       # noqa: BLE001 - before sql/056: automatic picks
        print(f"ncaab selection unavailable: {e}")
        return None


def cmd_buffer(day: dt.date, store: str) -> int:
    """X Studio graphics, then every X post of the day -> Buffer (ops.content_tick dispatches it for late Studio posts)."""
    if store == "supabase":
        studio_cards(day)
    push_buffer(day, store)
    return 0


def cmd_cleanup() -> int:
    cutoff = today_et() - dt.timedelta(days=KEEP_DAYS)
    old = db.select("content_posts", "image_path", {"post_date": f"lt.{cutoff}", "image_path": "not.is.null"})
    for p in sorted(set(old["image_path"])) if len(old) else []:
        db.storage_delete(BUCKET, p)
    try:                                         # public copies of the X cards (sql/039)
        pub = db.select("content_posts", "image_url", {"post_date": f"lt.{cutoff}", "image_url": "not.is.null"})
        for u in sorted(set(pub["image_url"])) if len(pub) else []:
            if buffer.public_path(u):
                db.storage_delete(buffer.PUBLIC_BUCKET, buffer.public_path(u))
    except Exception as e:                       # noqa: BLE001 - before sql/039
        print(f"public image cleanup skipped: {e}")
    try:                                         # Instagram carousel slides + public copies (card.slides / card.urls)
        cs = db.select("content_posts", "card", {"post_date": f"lt.{cutoff}", "platform": "eq.instagram",
                                                 "card": "not.is.null"})
        for c in cs["card"] if len(cs) else []:
            c = c if isinstance(c, dict) else {}
            for sp in (c.get("slides") or []) + [c[k] for k in ("video", "thumb") if c.get(k)]:
                db.storage_delete(BUCKET, sp)
            for u in (c.get("urls") or []) + [c[k] for k in ("video_url", "thumb_url") if c.get(k)]:
                if buffer.public_path(u):
                    db.storage_delete(buffer.PUBLIC_BUCKET, buffer.public_path(u))
    except Exception as e:                       # noqa: BLE001
        print(f"carousel cleanup skipped: {e}")
    n = db.delete("content_posts", {"post_date": f"lt.{cutoff}"})
    print(f"deleted {n} posts and {0 if old.empty else old['image_path'].nunique()} images before {cutoff}")
    return 0


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("task", choices=["shortlist", "picks", "results", "cleanup", "buffer", "ncaab", "ncaab-night"])
    ap.add_argument("--date", type=dt.date.fromisoformat)
    ap.add_argument("--picks-file")
    ap.add_argument("--store", choices=["local", "supabase"], default="local")
    ap.add_argument("--force", action="store_true")
    ap.add_argument("--weekly", action="store_true", help="results: add the weekly recap (automatic on Mondays)")
    a = ap.parse_args(argv)
    if a.task == "shortlist":
        return cmd_shortlist(a.date or today_et(), a.store, a.force)
    if a.task == "picks":
        return cmd_picks(a.date or today_et(), a.picks_file, a.store, a.force)
    if a.task == "results":
        return cmd_results(a.date or today_et() - dt.timedelta(days=1), a.store, True if a.weekly else None)
    if a.task == "ncaab":
        return cmd_ncaab(a.date or today_et(), a.picks_file, a.store, a.force)
    if a.task == "ncaab-night":                  # sql/065: tomorrow's college shortlist for the night agent (content.yml)
        return cmd_ncaab_night(a.date or today_et() + dt.timedelta(days=1), a.store)
    if a.task == "buffer":
        return cmd_buffer(a.date or today_et(), a.store)
    return cmd_cleanup()


if __name__ == "__main__":
    sys.exit(main())
