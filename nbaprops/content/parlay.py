"""Alt-line parlay of the day (replaces "model overs", user 2026-10-30): 3-4 overs we already like, each bumped down
to a lower rung of a sportsbook's milestone ladder ("4+ AST" when the main line is 5.5), all at ONE book (a parlay is
placed at one book), different games (books price same-game parlays differently), total -115 to +150.

No model distribution yet (M8), so a rung is judged on real data only: it must sit at least 1 below the main line
and our projection, and the player must have cleared it in >= 80% of his last 10 games.
"""
from __future__ import annotations

import datetime as dt
import itertools

import pandas as pd

PARLAY_BOOKS = ("draftkings", "fanduel", "betmgm", "fanatics")
PARLAY_START = dt.date(2026, 10, 30)     # the record counts alt parlays from here (older kind=parlay rows were overs)
MIN_ODDS, MAX_ODDS = -115, 150
LEG_MIN, LEG_MAX = -600, -150            # leg prices: -600 (dec 1.17) to -150 (dec 1.67)
MIN_RATE, MIN_GAMES = 0.8, 5
FRESH = dt.timedelta(hours=6)


def dec(american: float) -> float:
    a = float(american)
    return 1 + (a / 100 if a > 0 else 100 / -a)


def american(decimal: float) -> int:
    return int(round((decimal - 1) * 100)) if decimal >= 2 else int(round(-100 / (decimal - 1)))


def rung_label(line: float) -> str:
    return f"{int(round(line + 0.5))}+"


def leg_options(cands: pd.DataFrame, alts: pd.DataFrame, now: dt.datetime) -> list[dict]:
    """Every qualifying (pick, book, rung): over candidates we like x that book's milestone ladder."""
    if cands is None or alts is None or not len(cands) or not len(alts):
        return []
    a = alts[(alts["kind"] == "milestone") & alts["book"].isin(PARLAY_BOOKS) & ~alts["suspended"].astype(bool)
             & alts["over_price"].notna()].copy()
    a = a[pd.to_datetime(a["fetched_at"], utc=True) >= pd.Timestamp(now) - FRESH]
    if not len(a):
        return []
    by = {k: g for k, g in a.groupby(["player_key", "market"])}
    out = []
    for c in cands.to_dict("records"):
        if c["side"] != "over" or not c.get("l10_vals") or len(c["l10_vals"]) < MIN_GAMES:
            continue
        g = by.get((c["player_key"], c["market"]))
        if g is None:
            continue
        vals = [float(v) for v in c["l10_vals"]]
        for r in g.to_dict("records"):
            line, price = float(r["line"]), float(r["over_price"])
            if line > c["line"] - 1 or line > c["projection"] - 1 or not LEG_MIN <= price <= LEG_MAX:
                continue
            hits = sum(v > line for v in vals)
            if hits / len(vals) < MIN_RATE:
                continue
            out.append({**{k: c.get(k) for k in ("key", "player_key", "player_name", "team", "opponent", "matchup",
                                                 "tip_utc", "game_id", "market", "stat_label", "projection",
                                                 "projection_version", "l10_vals", "l10_opps")},
                        "main_line": float(c["line"]), "book": r["book"], "alt_line": line, "rung": rung_label(line),
                        "price": int(price), "hits": hits, "n": len(vals),
                        "score": (hits + 1) / (len(vals) + 2)})         # shrunk hit rate at the rung
    return out


def build(cands: pd.DataFrame, alts: pd.DataFrame, now: dt.datetime | None = None, legs=(4, 3)) -> dict | None:
    """Best parlay: highest product of shrunk rung hit rates, total odds in [MIN_ODDS, MAX_ODDS]; ties -> closer
    to +120. None when nothing fits (small slate, no ladders yet)."""
    now = now or dt.datetime.now(dt.timezone.utc)
    opts = leg_options(cands, alts, now)
    lo, hi = dec(MIN_ODDS), dec(MAX_ODDS)
    best = None
    for book in PARLAY_BOOKS:
        o = sorted([x for x in opts if x["book"] == book], key=lambda x: (-x["score"], -x["alt_line"]))
        per_player, pool = {}, []
        for x in o:                                    # top 2 rungs per player, best 24 options per book
            if per_player.get(x["player_key"], 0) < 2:
                per_player[x["player_key"]] = per_player.get(x["player_key"], 0) + 1
                pool.append(x)
        pool = pool[:24]
        for n in legs:
            for combo in itertools.combinations(pool, n):
                if len({x["player_key"] for x in combo}) < n or len({x["game_id"] for x in combo}) < n:
                    continue
                d = 1.0
                for x in combo:
                    d *= dec(x["price"])
                if not lo <= d <= hi:
                    continue
                score = 1.0
                for x in combo:
                    score *= x["score"]
                rank = (score, -abs(american(d) - 120))
                if best is None or rank > best[0]:
                    best = (rank, book, combo, d)
    if best is None:
        return None
    _, book, combo, d = best
    legs_out = sorted(({k: v for k, v in x.items() if k != "score"} for x in combo), key=lambda x: x["tip_utc"])
    return {"book": book, "legs": legs_out, "decimal": round(d, 4), "odds": american(d)}


def signature(p: dict | None) -> tuple:
    """Same parlay = same book and same legs (player, market, rung); prices may have moved."""
    if not p:
        return ()
    return (p["book"], tuple(sorted((x["player_key"], x["market"], float(x["alt_line"])) for x in p["legs"])))


def record(rows: pd.DataFrame) -> dict:
    """Alt-parlay record from content_picks kind=parlay legs since PARLAY_START: a loss if any leg lost, a win if every
    leg that counts won (void legs drop out), pending if a leg isn't graded."""
    w = l = 0
    if rows is not None and len(rows):
        r = rows[(rows["kind"] == "parlay") & (pd.to_datetime(rows["pick_date"]).dt.date >= PARLAY_START)]
        for _, g in r.groupby("pick_date"):
            res = list(g["result"])
            if any(x is None or x != x for x in res):
                continue
            if "loss" in res:
                l += 1
            elif "win" in res:
                w += 1
    return {"wins": w, "losses": l}


def result(legs: pd.DataFrame) -> str | None:
    res = list(legs["result"])
    if any(x is None or x != x for x in res):
        return None
    return "loss" if "loss" in res else "win" if "win" in res else "void"
