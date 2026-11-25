"""Pick shortlist, red flags, default selection and grading for the daily posts.

A candidate is one flagged prop (prop_edges_grouped, best offer per player+market+side), tier 'edge'. Since 2026-11-19
(user: too few posts under edge rule v2, ~4 flags a day) the posts may also use 'lean' candidates: the v2 rule's next-best
plays (rule_ev >= LEAN_EV_MIN, one per player, not flagged). Marketing only: the site, the board and the public record
still count flags only; leans rank below every edge. Red flags mark projections
that disagree with the market for reasons the model may not see yet (role change, injury, rookie prior, thin market).
The morning agent reviews the clean shortlist (plus news) and may override the default selection with a picks file.
"""
from __future__ import annotations

import datetime as dt
import json
import math

import pandas as pd

SPORTSBOOKS = ("draftkings", "fanduel", "betmgm", "pinnacle", "fanatics", "betrivers", "hardrock")
DFS = ("prizepicks", "underdog")
MARKET_LABEL = {"pts": "PTS", "reb": "REB", "ast": "AST", "fg3m": "3PM", "pra": "PRA", "pr": "P+R", "pa": "P+A",
                "ra": "R+A"}
POTD_MARKETS = ("pts", "reb", "ast", "fg3m", "pra")

# Red-flag thresholds (qualitative screen, not model parameters).
MIN_P_PLAY = 0.9
MIN_BOOKS = 3
MIN_GAP_ABS, MIN_GAP_REL = 4.0, 0.20        # projected minutes vs last-5 minutes, either way
MIN_GAP_SIDE_ABS, MIN_GAP_SIDE_REL = 2.5, 0.08   # ... in the direction of the pick (fewer minutes for an under)
MIN_RECENT_GAMES = 5
FORM_GAP_REL = 0.15                          # last-10 average on the other side of the line by > 15%
MAX_EDGE_RATIO = 4.0                         # bigger "edges" than this are usually news the model hasn't seen
MAX_PROB_EDGE_RATIO = 3.0   # same screen for M8 probability edges (2026-11-07: 3x ~ the top 1.5% of flags, as 4x was)
MAX_V2_EDGE_RATIO = 5.0     # edge rule v2 (sql/042): strength = EV / 3%, so 5x = 15% EV (the shrink already discounts the sim)
MIN_SEASON_GAMES = 2
LEAN_EV_MIN = 0.01          # marketing-only leans (v2 dates): expected return >= 1% at the best offer (site flags: 3%)
# Posted picks favor short prices (user 2026-11-23: losing days kill engagement; post value plays that hit more often).
# A sportsbook price in [SHORT_MIN, SHORT_MAX] -> `short_price`; ranked first, highest model chance first. Clean
# shortlists 11/8-11/22: top 5 a day at -110..-200 by model_prob 69.6% hit, +19% ROI, 12 winning days of 14 (score
# order: 52%, -4%). Rollback: SHORT_MAX = -10000 (nothing qualifies, the old order).
SHORT_MIN, SHORT_MAX = -200.0, -110.0


def season_start(day: dt.date) -> dt.date:
    return dt.date(day.year if day.month >= 8 else day.year - 1, 8, 1)


def american_profit(price: float | None) -> float:
    """Profit on a 1-unit win at an American price (-110 when unknown, e.g. DFS pick'em)."""
    p = -110.0 if price is None or (isinstance(price, float) and math.isnan(price)) else float(price)
    return p / 100 if p > 0 else 100 / -p


def log_features(log: list[dict], market: str, line: float, side: str, day: dt.date) -> dict:
    """Recent form for one player+market from player_game_log rows (newest first; finals before `day` only)."""
    games = [g for g in log if g["played"] and g["season_type"] in ("regular", "playoffs") and
             dt.date.fromisoformat(str(g["game_date"])) < day]
    start = season_start(day)
    season = [g for g in games if dt.date.fromisoformat(str(g["game_date"])) >= start]
    last10 = games[:10]
    vals10 = [float(g[market]) for g in last10 if g.get(market) is not None]
    hits = sum((v > line) if side == "over" else (v < line) for v in vals10)
    svals = [float(g[market]) for g in season if g.get(market) is not None]
    pool = season if season else games[:82]
    return {
        "season_games": len(season),
        "season_hits": sum((v > line) if side == "over" else (v < line) for v in svals),
        "season_avg": round(sum(float(g[market]) for g in pool) / len(pool), 1) if pool else None,
        "season_avg_label": f"This season ({len(season)} g)" if season else "Last season",
        "l10_avg": round(sum(vals10) / len(vals10), 1) if vals10 else None,
        "l10_vals": [v for v in reversed(vals10)],          # oldest -> newest, for the bar chart
        "l10_dates": [str(g["game_date"]) for g in reversed(last10)],
        "l10_opps": [g["opponent"] for g in reversed(last10)],
        "l10_hits": hits,
        "l10_n": len(vals10),
        "l5_min": round(sum(float(g["min"]) for g in games[:5]) / len(games[:5]), 1) if games else None,
        # game-by-game, newest first, for the write-ups (date, opponent, minutes, stat, started)
        "recent": [{"date": str(g["game_date"]), "opp": g["opponent"], "min": g["min"],
                    "stat": float(g[market]) if g.get(market) is not None else None, "starter": g.get("starter")}
                   for g in games[:6]],
    }


def red_flags(c: dict) -> list[str]:
    """Reasons to distrust a candidate; empty = clean."""
    f = []
    if (c.get("p_play") or 0) < MIN_P_PLAY:
        f.append(f"P(play) {c.get('p_play') or 0:.2f}")
    if c.get("injury_status"):
        f.append(f"injury report: {c['injury_status']}")
    if c.get("confidence") == "low":
        f.append("low confidence (few games / new team / return)")
    if (c.get("book_count") or 0) < MIN_BOOKS:
        f.append(f"thin market ({c.get('book_count') or 0} books)")
    cap = (MAX_V2_EDGE_RATIO if c.get("edge_rule") == "v2" else
           MAX_PROB_EDGE_RATIO if c.get("edge_type") == "probability" else MAX_EDGE_RATIO)
    if (c.get("edge_ratio") or 0) > cap:
        f.append(f"edge {c['edge_ratio']:.1f}x: books likely know something (role/injury)")
    pm, l5 = c.get("proj_min"), c.get("l5_min")
    if pm is not None and l5 is not None:
        gap = pm - l5
        if abs(gap) > max(MIN_GAP_ABS, MIN_GAP_REL * l5):
            f.append(f"minutes: projected {pm:.0f} vs last-5 {l5:.0f}")
        elif (gap < 0) == (c["side"] == "under") and abs(gap) > max(MIN_GAP_SIDE_ABS, MIN_GAP_SIDE_REL * l5):
            # the pick leans on a minutes change the market isn't pricing in
            f.append(f"minutes carry the pick: projected {pm:.0f} vs last-5 {l5:.0f}")
    elif l5 is None:
        f.append("no recent games")
    if 0 < (c.get("l10_n") or 0) < MIN_RECENT_GAMES:
        f.append(f"only {c['l10_n']} recent games")
    avg, line = c.get("l10_avg"), c["line"]
    if avg is not None and line:
        against = (avg - line) / line if c["side"] == "under" else (line - avg) / line
        if against > FORM_GAP_REL:
            f.append(f"recent form disagrees (L10 avg {avg} vs line {line})")
    sg = c.get("season_games") or 0
    if sg >= MIN_SEASON_GAMES and c.get("season_hits") == 0:
        f.append(f"this season 0/{sg} {c['side']}")
    if c["side"] == "under" and c.get("teammates_out"):
        f.append(f"teammate out: {', '.join(c['teammates_out'])} (usage up; model has no teammate adjustment yet)")
    if sg < MIN_SEASON_GAMES:
        f.append(f"{c.get('season_games') or 0} games this season")
    return f


def best_offer(offers: list[dict], books: tuple[str, ...], side: str) -> dict | None:
    """Best-priced unsuspended offer among `books` at the best line for `side`."""
    ok = [o for o in offers or [] if o["book"] in books and not o.get("suspended")]
    if not ok:
        return None
    # over: lowest line, then best price; under: highest line, then best price
    return min(ok, key=lambda o: (o["line"] if side == "over" else -o["line"], -(o.get("price") or -999)))


def pool(edges: pd.DataFrame, keep: set[str] | None = None) -> pd.DataFrame:
    """Shortlist rows: every flagged prop (tier 'edge') + on v2 dates the leans (tier 'lean'): unflagged props with
    rule_ev >= LEAN_EV_MIN, a model side and a real sportsbook / PrizePicks best offer (not Pinnacle), the player's
    best one, players without a flag only. `keep` = keys already recorded today (player_key|market|side): kept on a
    rebuild even after the line moved and the flag went away."""
    ok = ~edges["suspended"].fillna(False).astype(bool)
    key = edges["player_key"].astype(str) + "|" + edges["market"].astype(str) + "|" + edges["model_side"].astype(str)
    flagged = edges[(edges["flagged"].fillna(False).astype(bool) | key.isin(keep or set())) & ok].assign(tier="edge")
    if "rule_ev" not in edges or "edge_rule" not in edges:
        return flagged
    ev = pd.to_numeric(edges["rule_ev"], errors="coerce")
    lean = edges[ok & ~edges["flagged"].fillna(False).astype(bool) & (edges["edge_rule"] == "v2") & (ev >= LEAN_EV_MIN)
                 & edges["model_side"].notna() & ~edges["best_book"].isin(["pinnacle", "fliff"])
                 & ~edges["player_key"].isin(set(flagged["player_key"]))].copy()
    lean["_ev"] = ev[lean.index]
    lean = lean.sort_values("_ev", ascending=False).drop_duplicates(["game_id", "player_key"]).drop(columns="_ev")
    return pd.concat([flagged, lean.assign(tier="lean")], ignore_index=True)


def build_candidates(day: dt.date, edges: pd.DataFrame, proj: pd.DataFrame, logs: dict[str, list[dict]],
                     out_by_team: dict[str, list[str]] | None = None, keep: set[str] | None = None) -> pd.DataFrame:
    """One row per shortlist prop (pool(): flags + leans) with recent form, minutes and red flags (pure; inputs from Supabase).

    out_by_team: regular rotation players ruled out today, per team (see key_absences)."""
    rows = []
    pm = proj.set_index("player_key")["min"].to_dict() if len(proj) else {}
    for e in pool(edges, keep).to_dict("records"):
        if e["market"] not in MARKET_LABEL:
            continue
        offers = e["offers"] if isinstance(e["offers"], list) else json.loads(e["offers"] or "[]")
        side = e["model_side"]
        c = {k: e[k] for k in ("game_id", "game_date", "tip_utc", "matchup", "team", "opponent", "player_key",
                               "player_name", "market", "line", "projection", "edge_ratio", "book_count",
                               "confidence", "p_play", "injury_status", "projection_version")}
        c["injury_status"] = None if pd.isna(c["injury_status"]) else c["injury_status"]
        c["side"] = side
        c["tier"] = e.get("tier", "edge")
        c["edge_type"] = e.get("edge_type")
        c["edge_rule"] = e.get("edge_rule") or "v1"
        c["best_play"] = bool(e.get("best_play")) if e.get("best_play") is not None and not pd.isna(e.get("best_play")) else False
        pm_, nv_ = (e.get("model_p_over"), e.get("no_vig_over")) if side == "over" else (e.get("model_p_under"), e.get("no_vig_under"))
        c["model_prob"] = None if pm_ is None or pd.isna(pm_) else round(float(pm_), 3)     # M8: ours (blended) for the side
        c["book_prob"] = None if nv_ is None or pd.isna(nv_) else round(float(nv_), 3)      # the book's no-vig for the side
        c["best_book"], c["best_price"], c["best_line"] = e["best_book"], e["best_price"], e["best_line"]
        sb = best_offer(offers, SPORTSBOOKS, side)
        c["sb_book"], c["sb_line"], c["sb_price"] = (sb["book"], sb["line"], sb.get("price")) if sb else (None,) * 3
        c["offers"] = offers
        c["proj_min"] = pm.get(e["player_key"])
        c["teammates_out"] = [n for n in (out_by_team or {}).get(e["team"], []) if n != e["player_name"]]
        c.update(log_features(logs.get(e["player_key"], []), e["market"], e["line"], side, day))
        c["flags"] = red_flags(c)
        c["clean"] = not c["flags"]
        rows.append(c)
    out = pd.DataFrame(rows)
    if out.empty:
        return out
    hit = out["l10_hits"] / out["l10_n"].where(out["l10_n"] > 0)
    sbp = pd.to_numeric(out["sb_price"], errors="coerce")
    out["short_price"] = out["sb_book"].notna() & sbp.between(SHORT_MIN, SHORT_MAX)
    mp = pd.to_numeric(out["model_prob"], errors="coerce").fillna(0.5)
    # short-priced plays first (highest model chance first), then best plays, the other flags, then leans
    out["score"] = (100.0 * out["short_price"].astype(float) + 20.0 * mp + 10.0 * out["best_play"].astype(float)
                    + 5.0 * (out["tier"] == "edge") + out["edge_ratio"].fillna(0).clip(upper=3.0) + hit.fillna(0.5))
    return out.sort_values(["clean", "score"], ascending=False).reset_index(drop=True)


def key_absences(proj: pd.DataFrame, last_game: dict[str, str | None], day: dt.date,
                 min_minutes: float = 24.0, max_p_play: float = 0.25, recent_days: int = 10) -> dict[str, list[str]]:
    """Rotation players (projected >= 24 min when playing) unlikely to play today who played in the last 10 days:
    their usage goes to teammates, which the structural model doesn't redistribute yet (Phase 2, M7)."""
    out: dict[str, list[str]] = {}
    for r in proj.to_dict("records"):
        lg = last_game.get(r["player_key"])
        if (r.get("min") or 0) >= min_minutes and (r.get("p_play") if r.get("p_play") is not None else 1) <= max_p_play                 and lg and (day - dt.date.fromisoformat(str(lg))).days <= recent_days:
            out.setdefault(r["team"], []).append(r["player_name"])
    return out


def default_selection(cands: pd.DataFrame, n_props: int = 5, n_parlay: int = 3) -> dict:
    """Rules-only picks (fallback when the agent doesn't run): clean candidates, one prop per player."""
    clean = cands[cands["clean"]] if len(cands) else cands
    potd_pool = clean[clean["market"].isin(POTD_MARKETS) & clean["sb_book"].notna() &
                      (clean["sb_price"].fillna(-999) >= -150)]
    potd = potd_pool.iloc[0] if len(potd_pool) else None
    used = {potd["player_key"]} if potd is not None else set()
    props = []
    for r in clean.itertuples():
        if r.player_key in used:
            continue
        props.append(r.Index)
        used.add(r.player_key)
        if len(props) == n_props:
            break
    games, parlay = set(), []
    for r in clean[clean["side"] == "over"].itertuples():
        if r.game_id in games or (potd is not None and r.player_key == potd["player_key"]):
            continue
        parlay.append(r.Index)
        games.add(r.game_id)
        if len(parlay) == n_parlay:
            break
    key = lambda i: f"{cands.at[i, 'player_key']}|{cands.at[i, 'market']}|{cands.at[i, 'side']}"
    return {"potd": key(potd.name) if potd is not None else None, "props": [key(i) for i in props],
            "parlay": [key(i) for i in parlay], "notes": {}}


def pick_key(r) -> str:
    return f"{r['player_key']}|{r['market']}|{r['side']}"


def grade(side: str, line: float, actual: float | None, played: bool) -> str:
    if not played or actual is None:
        return "void"
    if actual == line:
        return "push"
    return "win" if (actual > line) == (side == "over") else "loss"


def units(result: str, price: float | None) -> float:
    return {"win": american_profit(price), "loss": -1.0}.get(result, 0.0)
