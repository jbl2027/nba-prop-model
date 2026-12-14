"""Daily Instagram Reels (2026-12-14, user: "actually entertaining / attention grabbing reels ... at least 3 per day";
the picks move to Stories). Templates: video/src/DailyReels.tsx (Remotion), rendered by video/render_daily.mjs.

  reveal  ~9:15 AM  "Last night's calls": yesterday's posted props flip to hit / miss (results run; 3+ graded props)
  sim     ~11:30 AM "We simulated it 10,000 times": one record edge's simulated outcomes vs the book line (picks run)
  quiz    ~2 PM     "Over or under?": another record edge, his last 10 games vs tonight's line, countdown, the model's side

Everything on screen sits inside the Instagram safe area (DailyReels.SAFE). Music: the royalty-free tracks in Storage
`content/music/` (user's library, 2026-12-14), a different one per reel, rotating by date; the Christmas track only
Dec 1-26; Kevin MacLeod (CC BY 4.0) gets the credit line in the caption. Any failure skips that reel, never the posts.
"""
from __future__ import annotations

import datetime as dt
import json
import math
import subprocess
import tempfile
from pathlib import Path

import pandas as pd

from .. import db
from . import reel

ROOT = Path(__file__).resolve().parents[2]
VIDEO = ROOT / "video"
IG_TAGS = "#NBAProps #PlayerProps #NBA #NBABets #PrizePicks"
STAT_LONG = {"pts": "points", "reb": "rebounds", "ast": "assists", "fg3m": "threes", "stl": "steals", "blk": "blocks",
             "tov": "turnovers", "pra": "pts + reb + ast", "pr": "pts + reb", "pa": "pts + ast", "ra": "reb + ast"}
STAT_WORDS = {"pra": "points + rebounds + assists", "pr": "points + rebounds", "pa": "points + assists", "ra": "rebounds + assists"}
STAT_SHORT = {"pts": "PTS", "reb": "REB", "ast": "AST", "fg3m": "3PM", "stl": "STL", "blk": "BLK", "tov": "TOV",
              "pra": "PRA", "pr": "P+R", "pa": "P+A", "ra": "R+A"}
PARTS = {"pts": ["pts"], "reb": ["oreb", "dreb"], "ast": ["ast"], "fg3m": ["fg3m"], "stl": ["stl"], "blk": ["blk"],
         "tov": ["tov"], "pra": ["pts", "oreb", "dreb", "ast"], "pr": ["pts", "oreb", "dreb"], "pa": ["pts", "ast"],
         "ra": ["oreb", "dreb", "ast"]}
CREDIT = {"kevin_macleod": 'Music: "Jay Jay" by Kevin MacLeod (incompetech.com), licensed under CC BY 4.0'}


def _decimal(price: float) -> float:
    return 1 + (price / 100 if price > 0 else 100 / -price)


def _title(s: str) -> str:
    return " + ".join(w.capitalize() if len(w) > 3 else w.capitalize() for w in s.split(" + "))


# ---------- data ----------
def record_edges(day: dt.date) -> pd.DataFrame:
    """Today's morning record edges (scope best), with tip time and the player's simulated points (star power)."""
    e = db.select("v_edge_results_props", "game_id,player_key,player_name,matchup,market,model_side,flag_line,flag_price,ev,"
                  "projection,book", {"game_date": f"eq.{day}", "scope": "eq.best", "is_final": "eq.true", "edge_rule": "eq.v2"})
    if e.empty:
        return e
    d = db.select("v_player_dists", "player_key,stat,mean,pmf,tip_utc",
                  {"game_date": f"eq.{day}", "player_key": f"in.({','.join(e['player_key'].astype(str).unique())})"})
    pts = d[d["stat"] == "pts"][["player_key", "mean", "tip_utc"]].rename(columns={"mean": "pts_mean"})
    e = e.merge(pts, on="player_key", how="left").merge(d[["player_key", "stat", "pmf"]], left_on=["player_key", "market"],
                                                       right_on=["player_key", "stat"], how="left")
    e["tip"] = pd.to_datetime(e["tip_utc"], utc=True)
    return e.sort_values("pts_mean", ascending=False)


def model_p(row: dict) -> float:
    """The record's probability for the flagged side (v2: consensus moved to the line with the sim shape)."""
    return (1 + float(row["ev"])) / _decimal(float(row["flag_price"]))


def tilt(pmf: list[dict], line: float, side: str, target: float) -> list[dict]:
    """Reshape the raw simulated curve so its mass past the line equals the model's probability (exponential tilt:
    same shape, shifted). The raw sim is overconfident at book lines (2026-11 calibration), so the reel's
    "N of 10,000" always matches the % we publish."""
    xs = [d["x"] for d in pmf]
    good = lambda x: x > line if side == "over" else x < line        # noqa: E731
    def mass(c: float) -> tuple[float, list[float]]:
        w = [d["p"] * math.exp(c * (x - line)) for d, x in zip(pmf, xs)]
        t = sum(w)
        return sum(v for v, x in zip(w, xs) if good(x)) / t, [v / t for v in w]
    lo, hi = -3.0, 3.0
    for _ in range(60):                         # mass(c) grows with c for overs, shrinks for unders
        mid = (lo + hi) / 2
        m, _ = mass(mid)
        if (m < target) == (side == "over"):
            lo = mid
        else:
            hi = mid
    _, ps = mass((lo + hi) / 2)
    return [{"x": x, "p": round(p, 5)} for x, p in zip(xs, ps)]


def sim_props(row: dict) -> dict | None:
    pmf = [{"x": int(p["x"]), "p": float(p["p"])} for p in (row.get("pmf") or []) if float(p["p"]) >= 0.002]
    if len(pmf) < 5:
        return None
    side = row["model_side"]
    pmf = [d for d in tilt(pmf, float(row["flag_line"]), side, model_p(row)) if d["p"] >= 0.002]
    return {"player": row["player_name"], "market": row["market"], "stat": STAT_SHORT[row["market"]], "statLong": STAT_LONG[row["market"]],
            "line": float(row["flag_line"]), "side": side, "projection": round(float(row["projection"]), 1),
            "matchup": row["matchup"], "pmf": pmf}


def last_games(player_key: str, market: str, n: int = 10) -> list[dict]:
    """His last n games this season (played minutes) for the market, oldest first, with the opponent."""
    if not str(player_key).isdigit():
        return []
    pg = db.select("player_games", "game_id,team,min," + ",".join(sorted({c for cs in PARTS.values() for c in cs})),
                   {"nba_player_id": f"eq.{player_key}"})
    if pg.empty:
        return []
    pg = pg[pd.to_numeric(pg["min"], errors="coerce").fillna(0) > 0]
    ids = sorted(pg["game_id"].astype(str), reverse=True)[:n + 10]   # ESPN ids grow with the date: recent first
    g = db.select("games", "game_id,game_date,home,away,season_type", {"game_id": f"in.({','.join(ids)})"})
    g = g[g["season_type"] != "preseason"]
    m = pg.astype({"game_id": str}).merge(g.astype({"game_id": str}), on="game_id").sort_values("game_date").tail(n)
    out = []
    for r in m.to_dict("records"):
        v = sum(float(r[c] or 0) for c in PARTS[market])
        out.append({"opp": r["away"] if r["team"] == r["home"] else r["home"], "v": int(round(v))})
    return out


def quiz_props(row: dict) -> dict | None:
    games = last_games(str(row["player_key"]), row["market"])
    if len(games) < 6:
        return None
    pct = round(100 * model_p(row))
    return {"player": row["player_name"], "market": row["market"], "statLong": _title(STAT_LONG[row["market"]]), "line": float(row["flag_line"]),
            "games": games, "modelSide": row["model_side"], "modelPct": int(pct), "projection": round(float(row["projection"]), 1),
            "matchup": row["matchup"]}


def reveal_props(slate: dt.date) -> dict | None:
    """Yesterday's posted props (content_picks kind prop), graded; 3+ needed."""
    cp = db.select("content_picks", "player_name,market,side,line,actual,result,recorded_at",
                   {"pick_date": f"eq.{slate}", "kind": "eq.prop"})
    cp = cp[cp["result"].isin(["win", "loss", "push"])] if len(cp) else cp
    if len(cp) < 3:
        return None
    calls = [{"player": r["player_name"], "prop": f"{r['side'].capitalize()} {float(r['line']):g} {_title(STAT_LONG.get(r['market'], r['market']))}",
              "actual": int(r["actual"]) if float(r["actual"]).is_integer() else float(r["actual"]), "result": r["result"]}
             for r in cp.sort_values("recorded_at").to_dict("records")][:5]
    return {"dateLabel": f"{slate:%a}, {slate:%b} {slate.day}", "calls": calls}


# ---------- captions ----------
def caption(kind: str, p: dict, credit: str | None) -> str:
    if kind == "sim":
        hits = sum(d["p"] for d in p["pmf"] if (d["x"] > p["line"] if p["side"] == "over" else d["x"] < p["line"]))
        body = (f"We simulated {p['player']}'s {STAT_WORDS.get(p['market'], p['statLong'])} tonight 10,000 times ({p['matchup']}). The book has "
                f"{p['line']:g}. {round(hits * 10000):,} of the 10,000 went {p['side']}.\n\n"
                f"Would you take it? Tell us below.")
    elif kind == "quiz":
        body = (f"{p['player']}: over or under {p['line']:g} {STAT_WORDS.get(p['market'], p['statLong'].lower())} tonight ({p['matchup']})? "
                f"Comment your pick before tip. The model's answer is at the end of the video.\n\nResults tomorrow.")
    else:
        w = sum(c["result"] == "win" for c in p["calls"]); l = sum(c["result"] == "loss" for c in p["calls"])
        body = (f"Last night's {len(p['calls'])} calls: {w} hit, {l} missed. Every pick is graded in public, the misses too.\n\n"
                f"Tonight's calls go up this morning.")
    return body + "\n\nThe full board and every graded pick: link in bio" + (f"\n\n{credit}" if credit else "") + f"\n\n{IG_TAGS}"


# ---------- render ----------
def tracks(day: dt.date) -> list[str]:
    names = sorted(n for n in db.storage_list("content", reel.MUSIC_PREFIX) if n.lower().endswith(reel.MUSIC_EXT))
    if not (day.month == 12 and day.day <= 26):
        names = [n for n in names if "christmas" not in n.lower()]
    return names


def pick_track(day: dt.date, k: int) -> str | None:
    """A different track per reel (k = 0, 1, 2), rotating by date."""
    names = tracks(day)
    return names[(day.toordinal() * 3 + k) % len(names)] if names else None


def credit_for(track: str | None) -> str | None:
    return next((c for key, c in CREDIT.items() if track and key in track.lower()), None)


def render(comp: str, props: dict, out_mp4: Path, day: dt.date, k: int) -> tuple[Path, Path, str | None]:
    """Remotion render (silent) -> + music (ffmpeg) -> cover frame. Returns (mp4, cover png, track name)."""
    exe = reel.ffmpeg_bin()
    if not exe:
        raise RuntimeError("ffmpeg not found")
    out_mp4.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory() as tmp:
        t = Path(tmp)
        pj, silent = t / "props.json", t / "silent.mp4"
        pj.write_text(json.dumps(props), encoding="utf-8")
        r = subprocess.run(["node", str(VIDEO / "render_daily.mjs"), comp, str(pj), str(silent)], cwd=VIDEO,
                           capture_output=True, text=True, timeout=900)
        if r.returncode != 0 or not silent.exists():
            raise RuntimeError(f"remotion {comp}: {(r.stderr or r.stdout)[-500:]}")
        name = pick_track(day, k)
        data = db.storage_get("content", f"{reel.MUSIC_PREFIX}/{name}") if name else None
        if data:
            track = t / f"track{Path(name).suffix}"
            track.write_bytes(data)
            sec = props.get("_sec") or 15
            af = f"[1:a]atrim=0:{sec},asetpts=PTS-STARTPTS,afade=t=in:d=0.3,afade=t=out:st={max(sec - 1.2, 0):.2f}:d=1.2,volume=0.8[a]"
            subprocess.run([exe, "-y", "-loglevel", "error", "-i", str(silent), "-stream_loop", "-1", "-i", str(track),
                            "-filter_complex", af, "-map", "0:v", "-map", "[a]", "-c:v", "copy", "-c:a", "aac", "-b:a", "160k",
                            "-shortest", "-movflags", "+faststart", str(out_mp4)], check=True, capture_output=True, timeout=300)
        else:                                    # silent track (valid for Instagram)
            subprocess.run([exe, "-y", "-loglevel", "error", "-i", str(silent), "-f", "lavfi", "-i", "anullsrc=r=44100:cl=stereo",
                            "-map", "0:v", "-map", "1:a", "-c:v", "copy", "-c:a", "aac", "-shortest", "-movflags", "+faststart",
                            str(out_mp4)], check=True, capture_output=True, timeout=300)
            name = None
    cover = out_mp4.with_suffix(".png")
    subprocess.run([exe, "-y", "-loglevel", "error", "-sseof", "-0.4", "-i", str(out_mp4), "-frames:v", "1", str(cover)],
                   check=True, capture_output=True, timeout=120)
    return out_mp4, cover, name


SECONDS = {"SimReel": 15.0, "QuizReel": 14.0}


def build(kind: str, props: dict, day: dt.date, out_dir: Path, post_at: str, k: int) -> dict | None:
    """One content_posts row (Instagram Reel) for the format; None on any failure."""
    comp = {"sim": "SimReel", "quiz": "QuizReel", "reveal": "RevealReel"}[kind]
    sec = SECONDS.get(comp) or (60 + len(props.get("calls", [])) * 54 + 110) / 30
    try:
        mp4, cover, track = render(comp, {**props, "_sec": sec}, out_dir / f"reel-{kind}.mp4", day, k)
    except Exception as e:                       # noqa: BLE001 - a reel never blocks the other posts
        print(f"reel {kind} skipped: {e}")
        return None
    print(f"reel {kind}: {mp4.name} ({sec:.1f} s, music {track or 'none'})")
    return {"name": f"ig_reel_{kind}", "platform": "instagram", "body": caption(kind, props, credit_for(track)),
            "image": cover.name, "video": mp4.name, "thumb": cover.name, "post_at": post_at, "_cover": cover}


def picks_reels(day: dt.date, out_dir: Path, at) -> list[dict]:
    """sim (~11:30) + quiz (~2 PM) from today's record edges: the biggest names first, two different players, each
    game tipping at least 90 minutes after its post."""
    try:
        e = record_edges(day)
    except Exception as ex:                      # noqa: BLE001
        print(f"reels: no edges ({ex})")
        return []
    if e.empty:
        return []
    out, used = [], set()
    for kind, t, k in (("sim", dt.time(11, 30), 1), ("quiz", dt.time(14, 0), 2)):
        post = at(t)
        when = pd.Timestamp(dt.datetime.combine(day, dt.datetime.strptime(post, "%I:%M %p").time()), tz="America/New_York")
        for row in e.to_dict("records"):
            if row["player_key"] in used or pd.isna(row["tip"]) or row["tip"] < when + pd.Timedelta(minutes=90):
                continue
            props = sim_props(row) if kind == "sim" else quiz_props(row)
            if not props:
                continue                         # no curve / too few games: next name
            p = build(kind, props, day, out_dir, post, k)
            if p:
                out.append(p)
                used.add(row["player_key"])
            break
    return out


def reveal_reel(slate: dt.date, today: dt.date, out_dir: Path, post_at: str) -> list[dict]:
    try:
        props = reveal_props(slate)
    except Exception as ex:                      # noqa: BLE001
        print(f"reveal reel: no picks ({ex})")
        return []
    if not props:
        print(f"reveal reel skipped: fewer than 3 graded props for {slate}")
        return []
    p = build("reveal", props, today, out_dir, post_at, 0)
    return [p] if p else []
