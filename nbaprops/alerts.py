"""Intraday edge alerts to ntfy (user 2026-12-05; research reports/intraday_alerts_phase0.md).

Runs at the end of every prop-lines run (scripts/lines.py), right after the dashboard store refresh, on the odds we
already pull (no extra PropLine requests). Frozen rule from the Phase 0 backtest (11/8-12/4 replay of the live v2 rule):

Sportsbooks: a prop + side that is a live v2 flag now (store_edges.flagged, rule_ev = the flag's EV) but was NOT one
  of the 10 AM record flags (store_edge_flags version 'morning'), at its first appearance after the morning run:
  - EV >= 8% and tip 30+ min away -> alert now;
  - EV 5-8% (tip 30+ min away) -> 'pending'; alert at the NEXT lines run if still flagged with EV >= 5%, else expired;
  - otherwise logged as 'seen' (never alerted later: the backtest counted first appearances only).
  Bet = the best flagged sportsbook offer then (highest EV). One alert per prop + side per day.
PrizePicks: a 5-pick Flex from the site optimizer's rule (src/lib/pp.ts: legs = PrizePicks props at p >= 55% from
  v_edges, best p first, one per player, no two teammates' points overs, 2+ teams), only when every leg tips 30+ min
  from now, it holds at least one leg that was not a 55%+ leg at the morning run, and it differs by 4+ legs from the
  morning slip and from every slip already sent that day (user 2026-12-05). At most 3 a day.

Everything (sent, pending, seen, baseline) is logged in `edge_alerts` (sql/072, service role only) so the alerts can be
graded. NTFY_TOPIC (env / GitHub secret) unset = off. Never fails the lines run.
"""
from __future__ import annotations

import datetime as dt
import itertools as it
import json
import logging
import math
import os
from zoneinfo import ZoneInfo

import requests

log = logging.getLogger(__name__)
ET = ZoneInfo("America/New_York")
SB_EV_NOW, SB_EV_CONFIRM, MIN_TO_TIP = 0.08, 0.05, 30
PP_MIN_P, PP_LEGS, PP_MIN_DIFF, PP_MAX_DAY = 0.55, 5, 4, 3
FLEX5 = {5: 10.0, 4: 2.0, 3: 0.4}
PP_PRICE = -119
BOOKS = {"draftkings": "DraftKings", "fanduel": "FanDuel", "betmgm": "BetMGM", "fanatics": "Fanatics", "betrivers": "BetRivers",
         "hardrock": "Hard Rock", "hard_rock": "Hard Rock", "pinnacle": "Pinnacle", "fliff": "Fliff", "prizepicks": "PrizePicks"}
STAT = {"pts": "PTS", "reb": "REB", "ast": "AST", "fg3m": "3PM", "pra": "PRA", "pr": "P+R", "pa": "P+A", "ra": "R+A"}
SITE = "https://theproppredictor.com"


# ------------------------------------------------------------------ pure helpers (unit tested)
def american(p: float) -> str:
    p = min(max(p, 1e-6), 1 - 1e-6)
    return f"-{round(100 * p / (1 - p))}" if p >= 0.5 else f"+{round(100 * (1 - p) / p)}"


def pp_p(row: dict) -> float | None:
    """The site optimizer's leg probability: P(model side) given no push."""
    if row.get("model_p_over") is None or row.get("model_side") is None:
        return None
    push = float(row.get("model_p_push") or 0)
    raw = float(row["model_p_over"]) if row["model_side"] == "over" else (
        float(row["model_p_under"]) if row.get("model_p_under") is not None else 1 - float(row["model_p_over"]) - push)
    return min(max(raw / max(1 - push, 1e-9), 0.0), 1.0)


def leg_id(r: dict) -> str:
    return f"{r['player_key']}|{r['market']}|{r['side']}"


def auto_slip(legs: list[dict], k: int = PP_LEGS) -> list[dict]:
    """Same as the site's autoSlip: best p first, one per player, no two teammates' points overs, 2+ teams."""
    out: list[dict] = []
    for l in sorted(legs, key=lambda x: -x["p"]):
        if any(o["player_key"] == l["player_key"] for o in out):
            continue
        if any(o["team"] == l["team"] and o["market"] == l["market"] == "pts" and o["side"] == l["side"] == "over" for o in out):
            continue
        out.append(l)
        if len(out) == k:
            break
    if len(out) == k and len({o["team"] for o in out}) < 2:
        alt = next((l for l in sorted(legs, key=lambda x: -x["p"])
                    if l["team"] != out[0]["team"] and all(o["player_key"] != l["player_key"] for o in out)), None)
        if alt is None:
            return []
        out[k - 1] = alt
    return out if len(out) == k else []


def flex5_dist(ps: list[float]) -> list[tuple[float, float]]:
    d = []
    for o in it.product([0, 1], repeat=len(ps)):
        pr = math.prod(q if b else 1 - q for q, b in zip(ps, o))
        d.append((pr, FLEX5.get(sum(o), 0.0)))
    return d


def kelly(dist: list[tuple[float, float]]) -> float:
    g = lambda f: sum(p * math.log(max(1 + f * (m - 1), 1e-12)) for p, m in dist)
    lo, hi = 0.0, 0.5
    for _ in range(80):
        a, b = lo + (hi - lo) / 3, hi - (hi - lo) / 3
        lo, hi = (a, hi) if g(a) < g(b) else (lo, b)
    f = (lo + hi) / 2
    return f if g(f) > 0 else 0.0


def slip_is_new(ids: frozenset, base_new: set, earlier: list[frozenset]) -> bool:
    """>= 1 leg that wasn't a morning 55%+ leg, and 4+ legs different from every earlier slip (morning + sent)."""
    return bool(ids & base_new) and all(len(ids - s) >= PP_MIN_DIFF for s in earlier)


def sb_decide(ev: float, mins_to_tip: float) -> str:
    if mins_to_tip < MIN_TO_TIP:
        return "seen"
    return "send" if ev >= SB_EV_NOW else "pending" if ev >= SB_EV_CONFIRM else "seen"


# ------------------------------------------------------------------ ntfy
def ntfy(topic: str, title: str, body: str, tags: str = "", click: str | None = None, priority: int = 4) -> None:
    """JSON publish (UTF-8 safe titles; headers are ASCII-only)."""
    msg = {"topic": topic, "title": title, "message": body, "priority": priority, "tags": [t for t in tags.split(",") if t]}
    if click:
        msg["click"] = click
    r = requests.post("https://ntfy.sh/", json=msg, timeout=15)
    r.raise_for_status()


def tip_et(tip_utc: str) -> str:
    t = dt.datetime.fromisoformat(str(tip_utc).replace("Z", "+00:00")).astimezone(ET)
    return t.strftime("%-I:%M %p ET") if os.name != "nt" else t.strftime("%I:%M %p ET").lstrip("0")


def fmt_price(p) -> str:
    p = int(round(float(p)))
    return f"+{p}" if p > 0 else str(p)


def sb_message(r: dict) -> tuple[str, str]:
    side = "Over" if r["model_side"] == "over" else "Under"
    p = float(r["model_p_over"] if r["model_side"] == "over" else r["model_p_under"]) / max(1 - float(r.get("model_p_push") or 0), 1e-9)
    title = f"New edge: {r['player_name']} {side} {r['line']:g} {STAT.get(r['market'], r['market'])}"
    body = (f"{BOOKS.get(r['book'], r['book'])} {fmt_price(r['price'])} · EV +{100 * float(r['rule_ev']):.1f}% · our fair {american(p)}\n"
            f"{r['matchup']} · tip {tip_et(r['tip_utc'])}"
            + ("\nBest play tier" if r.get("best_play") else ""))
    return title, body


def pp_message(slip: list[dict], ev: float, kf: float, n_new: int) -> tuple[str, str]:
    title = f"PrizePicks 5-pick Flex · EV +{100 * ev:.0f}%"
    lines = [f"{'* ' if l['is_new'] else ''}{l['player_name']} {'Over' if l['side'] == 'over' else 'Under'} {l['line']:g} "
             f"{STAT.get(l['market'], l['market'])} ({100 * l['p']:.0f}%)" for l in slip]
    stake = f"Kelly {100 * kf:.1f}% of bankroll; a quarter of that ({100 * kf / 4:.1f}%) is safer." if kf > 0 else "No Kelly stake."
    body = "\n".join(lines) + f"\n* = new since the morning ({n_new})\nPays 10x / 2x / 0.4x. {stake}\nFirst tip {tip_et(min(l['tip_utc'] for l in slip))}"
    return title, body


def morning_sb_message(flags: list[dict]) -> tuple[str, str]:
    """The 10 AM record's sportsbook picks, best offer per prop (one notification)."""
    if not flags:
        return "10 AM board: no sportsbook picks today", "Nothing cleared the bar this morning. Intraday alerts still run."
    flags = sorted(flags, key=lambda r: (str(r["tip_utc"]), -float(r["ev"] or 0)))
    lines = [f"{'★ ' if r.get('best_play') else ''}{r['player_name']} {'Over' if r['model_side'] == 'over' else 'Under'} "
             f"{float(r['flag_line']):g} {STAT.get(r['market'], r['market'])} · {BOOKS.get(r['book'], r['book'])} "
             f"{fmt_price(r['flag_price'])} · EV +{100 * float(r['ev'] or 0):.1f}%" for r in flags]
    n_best = sum(bool(r.get("best_play")) for r in flags)
    return (f"10 AM board: {len(flags)} sportsbook pick{'s' if len(flags) != 1 else ''}",
            "\n".join(lines) + (f"\n★ = best play ({n_best})" if n_best else ""))


def morning_pp_message(slip: list[dict], ev: float, kf: float) -> tuple[str, str]:
    lines = [f"{l['player_name']} {'Over' if l['side'] == 'over' else 'Under'} {float(l['line']):g} "
             f"{STAT.get(l['market'], l['market'])} ({100 * l['p']:.0f}%)" for l in slip]
    stake = f"Kelly {100 * kf:.1f}% of bankroll; a quarter of that ({100 * kf / 4:.1f}%) is safer." if kf > 0 else "No Kelly stake."
    return (f"Morning PrizePicks 5-pick Flex · EV +{100 * ev:.0f}%",
            "\n".join(lines) + f"\nPays 10x / 2x / 0.4x. {stake}\nFirst tip {tip_et(min(l['tip_utc'] for l in slip))}")


# ------------------------------------------------------------------ the run
def _rows(df) -> list[dict]:
    return [{k: (None if isinstance(v, float) and v != v else v) for k, v in r.items()} for r in df.to_dict("records")] if len(df) else []


def run(et_date: dt.date | None = None, now: dt.datetime | None = None, send: bool = True,
        live: set | None = None, fetched: set | None = None) -> str:
    """live / fetched = offers and games in this lines run's feed (lines.live_key). Given, an offer is used only if
    it was in the feed just now: the store keeps a book's last row after the book drops the prop (2026-12-05: a
    FanDuel PRA 12.5 alert two hours after FanDuel moved off it)."""
    topic = os.environ.get("NTFY_TOPIC")
    if not topic:
        return "Alerts: off (no NTFY_TOPIC)."
    try:
        return _run(topic, et_date, now, send, live, fetched)
    except Exception as e:                       # noqa: BLE001 - alerts never fail the lines run
        log.warning("alerts failed: %s", e)
        return f"Alerts failed ({type(e).__name__}: {str(e)[:160]})."


def is_live(r, live: set | None, fetched: set | None) -> bool:
    if live is None:                              # dry runs / no feed context: no check
        return True
    from nbaprops.lines import live_key
    return str(r["game_id"]) in (fetched or set()) and live_key(r) in live


def _run(topic: str, et_date, now, send: bool, live=None, fetched=None) -> str:
    import pandas as pd
    from nbaprops import db
    now = now or dt.datetime.now(dt.timezone.utc)
    day = et_date or now.astimezone(ET).date()
    if not db.exists("edge_alerts"):
        return "Alerts: table edge_alerts missing (run sql/072)."
    cols = ("game_id,tip_utc,matchup,team,player_key,player_name,market,book,line,over_price,under_price,suspended,model_side,"
            "model_p_over,model_p_under,model_p_push,flagged,best_play,rule_ev,edge_rule,projection_version")
    E = db.select("store_edges", cols, {"game_date": f"eq.{day}", "or": "(flagged.is.true,book.eq.prizepicks)"})   # ~10% of rows
    if E.empty:
        return "Alerts: no edges today."
    E = E[E.projection_version.isin(["morning", "pre-tip"]) & (E.edge_rule == "v2")]     # only after the morning run
    if E.empty:
        return "Alerts: waiting for the morning run."
    tip = pd.to_datetime(E.tip_utc, utc=True, format="ISO8601")
    E = E.assign(mins=(tip - now).dt.total_seconds() / 60)
    E = E[E.mins > 0]
    n_stale = 0
    if live is not None:
        ok = [is_live(r, live, fetched) for r in _rows(E)]
        n_stale = int(len(ok) - sum(ok))
        E = E[ok]
    log_rows = _rows(db.select("edge_alerts", "*", {"alert_date": f"eq.{day}"}))
    have = {(r["kind"], r["key"]): r for r in log_rows}
    runs = db.select("edge_alert_runs", "run_at", {"alert_date": f"eq.{day}"})
    prev_run = pd.to_datetime(runs.run_at, utc=True, format="ISO8601").max() if len(runs) else None
    ts = lambda v: pd.Timestamp(v).tz_convert("UTC") if pd.Timestamp(v).tzinfo else pd.Timestamp(v).tz_localize("UTC")
    out_rows, sent = [], []

    # ---- sportsbooks
    MF = db.select("store_edge_flags", "game_id,tip_utc,player_key,player_name,market,model_side,book,flag_line,flag_price,ev,best_play",
                   {"game_date": f"eq.{day}", "version": "eq.morning"})
    morning = set(map(tuple, MF[["game_id", "player_key", "market", "model_side"]].values)) if len(MF) else set()
    # ---- morning summary (user 2026-12-05): the 10 AM record's sportsbook picks, once a day (no picks: one note at noon)
    if ("sb", "morning-summary") not in have and (len(MF) or now.astimezone(ET).hour >= 12):
        sbf = MF[MF.book != "prizepicks"] if len(MF) else MF
        best = _rows(sbf.sort_values("ev", ascending=False).drop_duplicates(["game_id", "player_key", "market", "model_side"])) if len(sbf) else []
        row = {"alert_date": str(day), "kind": "sb", "key": "morning-summary", "status": "sent", "first_seen_at": now.isoformat(),
               "sent_at": now.isoformat(), "ev": float(len(best))}
        out_rows.append(row)
        sent.append(("morning_sb", best, row))
    F = E[E.flagged.astype(bool) & (E.book != "prizepicks") & E.rule_ev.notna()].copy()
    F["price"] = [r.over_price if r.model_side == "over" else r.under_price for r in F.itertuples()]
    F = F.sort_values("rule_ev", ascending=False).drop_duplicates(["game_id", "player_key", "market", "model_side"])
    cur = {}
    for r in _rows(F):
        k = (r["game_id"], r["player_key"], r["market"], r["model_side"])
        if k in morning:
            continue
        key = "|".join(k); cur[key] = r
        old = have.get(("sb", key))
        base = {"alert_date": str(day), "kind": "sb", "key": key, "game_id": r["game_id"], "player_key": r["player_key"],
                "player_name": r["player_name"], "market": r["market"], "side": r["model_side"], "book": r["book"],
                "line": r["line"], "price": r["price"], "ev": r["rule_ev"], "tip_utc": r["tip_utc"], "best_play": bool(r.get("best_play"))}
        if old is None:
            st = sb_decide(float(r["rule_ev"]), r["mins"])
            row = {**base, "status": "sent" if st == "send" else st, "first_seen_at": now.isoformat(),
                   "sent_at": now.isoformat() if st == "send" else None}
            out_rows.append(row)
            if st == "send":
                sent.append(("sb", r, row))
        elif old["status"] == "pending":
            confirm_run = prev_run is not None and ts(old["first_seen_at"]) >= prev_run - pd.Timedelta(seconds=1)   # seen at the previous run
            if confirm_run and float(r["rule_ev"]) >= SB_EV_CONFIRM and r["mins"] >= MIN_TO_TIP:
                row = {**base, "status": "sent", "first_seen_at": old["first_seen_at"], "sent_at": now.isoformat()}
                out_rows.append(row)
                sent.append(("sb", r, row))
            else:
                out_rows.append({**old, "status": "expired"})
    for (kind, key), old in have.items():         # pending but no longer flagged this run -> expired
        if kind == "sb" and old["status"] == "pending" and key not in cur                 and (live is None or str(old.get("game_id")) in (fetched or set())):   # game not pulled this run: wait
            out_rows.append({**old, "status": "expired"})

    # ---- PrizePicks 5-pick Flex
    P = E[(E.book == "prizepicks") & ~E.suspended.astype(bool)]
    legs = []
    for r in _rows(P):
        p = pp_p(r)
        if p is not None and p >= PP_MIN_P:
            legs.append({**r, "p": p, "side": r["model_side"]})
    base_legs = [r for r in log_rows if r["kind"] == "pp_base"]
    if not base_legs:
        base_legs = _morning_pp_legs(day, E.game_id.unique())
        out_rows += [{"alert_date": str(day), "kind": "pp_base", "key": leg_id(l), "game_id": l["game_id"], "player_key": l["player_key"],
                      "player_name": l["player_name"], "market": l["market"], "side": l["side"], "line": l["line"], "ev": l["p"],
                      "tip_utc": l["tip_utc"], "status": "baseline", "first_seen_at": now.isoformat()} for l in base_legs]
        if not base_legs:                         # marker: the morning had no 55%+ legs (don't re-query every run)
            out_rows.append({"alert_date": str(day), "kind": "pp_base", "key": "none", "status": "baseline", "first_seen_at": now.isoformat()})
        mslip = auto_slip([l for l in base_legs if l.get("team")])
        if mslip:
            mdist = flex5_dist([l["p"] for l in mslip]); mev = sum(p * m for p, m in mdist) - 1
            row = {"alert_date": str(day), "kind": "pp_slip", "key": "morning", "status": "baseline", "ev": mev,
                   "first_seen_at": now.isoformat(), "legs": sorted(leg_id(l) for l in mslip),
                   "payload": {"legs": [{k: l.get(k) for k in ("game_id", "player_key", "player_name", "market", "side", "line", "p")} for l in mslip],
                               "kelly": kelly(mdist), "notified": mev > 0}}
            out_rows.append(row)
            if mev > 0:                           # the morning optimizer slip, sent with the morning summary (user 2026-12-05)
                sent.append(("pp_morning", (mslip, mev, kelly(mdist)), row))
    base_ids = {r["key"] if "key" in r else leg_id(r) for r in base_legs}
    earlier = [frozenset(json.loads(r["legs"]) if isinstance(r["legs"], str) else r["legs"]) for r in log_rows + out_rows
               if r["kind"] == "pp_slip" and r.get("legs")]
    n_sent_pp = sum(1 for r in log_rows if r["kind"] == "pp_slip" and r["status"] == "sent")
    open_legs = [l for l in legs if l["mins"] >= MIN_TO_TIP]
    slip = auto_slip(open_legs)
    if slip and n_sent_pp < PP_MAX_DAY:
        ids = frozenset(leg_id(l) for l in slip)
        new_ids = {leg_id(l) for l in legs} - base_ids
        if slip_is_new(ids, new_ids, earlier):
            ps = [l["p"] for l in slip]; dist = flex5_dist(ps)
            ev = sum(p * m for p, m in dist) - 1
            if ev > 0:
                for l in slip:
                    l["is_new"] = leg_id(l) in new_ids
                row = {"alert_date": str(day), "kind": "pp_slip", "key": now.strftime("%H%M%S"), "status": "sent",
                       "first_seen_at": now.isoformat(), "sent_at": now.isoformat(), "ev": ev, "legs": sorted(ids),
                       "payload": {"legs": [{k: l[k] for k in ("game_id", "player_key", "player_name", "market", "side", "line", "p", "is_new")} for l in slip],
                                   "kelly": kelly(dist)}}
                out_rows.append(row)
                sent.append(("pp", (slip, ev, kelly(dist), sum(l["is_new"] for l in slip)), row))

    # ---- send, then log. A failed alert is logged as 'error' (never resent as new); a failed morning summary is not
    # logged, so the next run retries it.
    n_ok = 0
    order = {"morning_sb": 0, "pp_morning": 1, "sb": 2, "pp": 3}
    for kind, obj, row in sorted(sent, key=lambda s: order[s[0]]):
        title, body = {"sb": lambda: sb_message(obj), "pp": lambda: pp_message(*obj),
                       "morning_sb": lambda: morning_sb_message(obj), "pp_morning": lambda: morning_pp_message(*obj)}[kind]()
        sb_like = kind in ("sb", "morning_sb")
        try:
            if send:
                ntfy(topic, title, body, tags={"sb": "moneybag", "pp": "dart", "morning_sb": "sunrise", "pp_morning": "dart"}[kind],
                     click=f"{SITE}/edges" if sb_like else f"{SITE}/tools?tool=prizepicks",
                     priority=3 if kind.endswith("morning") or kind == "morning_sb" else 4)
            n_ok += 1
        except Exception as e:                   # noqa: BLE001
            log.warning("ntfy failed: %s", e)
            if kind == "morning_sb":
                out_rows.remove(row)
            elif kind == "pp_morning":
                row["payload"]["notified"] = False
            else:
                row["status"] = "error"
    if out_rows:
        cols = ["alert_date", "kind", "key", "game_id", "player_key", "player_name", "market", "side", "book", "line", "price",
                "ev", "tip_utc", "best_play", "status", "first_seen_at", "sent_at", "legs", "payload"]
        df = pd.DataFrame([{c: r.get(c) for c in cols} for r in out_rows]).drop_duplicates(["alert_date", "kind", "key"], keep="last")
        for c in ("legs", "payload"):
            df[c] = df[c].apply(lambda v: None if v is None or (isinstance(v, float) and v != v) else json.dumps(v) if not isinstance(v, str) else v)
        db.upsert("edge_alerts", df, "alert_date,kind,key")
    db.upsert("edge_alert_runs", pd.DataFrame([{"run_at": now.isoformat(), "alert_date": str(day), "sent": n_ok}]), "run_at")
    n = lambda k: sum(s[0] == k for s in sent)
    return (f"Alerts: {n_ok} sent ({n('sb')} sportsbook, {n('pp')} PrizePicks slip"
            + (", morning summary" if n("morning_sb") else "") + (", morning PrizePicks slip" if n("pp_morning") else "") + ")"
            + (f"; {n_stale} offers skipped (not in this pull's feed)." if n_stale else "."))


def _morning_pp_legs(day: dt.date, game_ids) -> list[dict]:
    """PrizePicks legs at p >= 55% in the MORNING run's own flag-time numbers (edge_calc purpose 'flag', mode 'morning')."""
    from nbaprops import db
    out = []
    for g in game_ids:
        x = db.select("edge_calc", "game_id,player_key,player_name,team,market,line,v2_pe,v2_side,v2_elig,p_push,tip_utc",
                      {"game_id": f"eq.{g}", "book": "eq.prizepicks", "purpose": "eq.flag", "mode": "eq.morning"})
        for r in _rows(x):
            if not r.get("v2_elig") or r.get("v2_pe") is None:
                continue
            p = float(r["v2_pe"]) if r["v2_side"] == "over" else 1 - float(r["v2_pe"])
            if p >= PP_MIN_P:
                out.append({**r, "side": r["v2_side"], "p": p})
    return out
