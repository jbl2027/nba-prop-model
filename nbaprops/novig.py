"""Novig exchange: NBA prop collection, pricing after the taker fee, and a guarded bot (sql/085, docs/NOVIG_BOT.md).

Runs at the end of every lines.yml run (scripts/lines.py; never fails it):
  1. collect  - Novig's PUBLIC catalog (production book, no key, no PropLine quota) for today's NBA player props
                -> novig_markets (current state) + novig_quotes (change-only; every row in the final 30 min).
  2. evaluate - every quote priced with our v2 fair at Novig's strike (public.novig_fair -> ops.bet_nba_fair, the My Bets
                math) after Novig's taker fee -> novig_evals (sides with EV >= 0).
  3. bot      - novig_bot_config.env: 'shadow' = pick bets on the real book under the guardrails and simulate the fill from
                its depth (nothing sent); 'paper' = also send IOC orders to Novig's play-money exchange (needs NOVIG_KEY_ID /
                NOVIG_PRIVATE_KEY from paper.novig.com); 'production' = real money, only on the user's go.
  4. grade    - public.novig_bot_grade() (box scores) + closing price / CLV for orders whose game has tipped.

Novig units: a price is a probability string on a 279-step grid; 1 contract pays 1 cent; every order BUYS an outcome
(the ask for OVER = 1 - best UNDER bid). Taker fee per contract = c * P * (1 - P), c from market.fee.preGame.
"""
from __future__ import annotations

import base64
import datetime as dt
import hashlib
import json
import logging
import math
import os
import time
import uuid
from urllib.parse import quote, unquote, urlencode
from zoneinfo import ZoneInfo

import requests

log = logging.getLogger(__name__)
ET = ZoneInfo("America/New_York")
HOSTS = {"production": "https://api.novig.com", "paper": "https://api.paper.novig.com"}
CONTRACT = 0.01                                   # dollars paid by one winning contract
TIME_BOX = 90                                     # seconds of pricing per run (lines.yml has a short timeout)

# Novig marketType -> our market code (the 8 markets the edge rule prices)
TYPES = {"POINTS": "pts", "REBOUNDS": "reb", "ASSISTS": "ast", "THREE_POINTERS_MADE": "fg3m",
         "POINTS_REBOUNDS_ASSISTS": "pra", "POINTS_REBOUNDS": "pr", "POINTS_ASSISTS": "pa", "REBOUNDS_ASSISTS": "ra"}
ALL_TYPES = [t for b in TYPES for t in (b, b + "_PROTECTED")]


# ------------------------------------------------------------------------------------------------ prices and fees
def snap_down(p: float) -> float | None:
    """Largest grid price <= p (grid: 0.001-0.050 by 0.001, 0.055-0.945 by 0.005, 0.950-0.999 by 0.001)."""
    m = int(math.floor(p * 1000 + 1e-9))
    if m < 1:
        return None
    m = min(m, 999)
    if 51 <= m <= 949:
        m -= m % 5
        if m < 55:
            m = 50
    return m / 1000


def grid_up(p: float) -> float | None:
    """Next grid price strictly above p."""
    m = int(round(p * 1000))
    if m < 50 or m >= 950:
        m += 1
    else:
        m += 5 - m % 5                    # 50 -> 55, 52 -> 55, 945 -> 950
    return m / 1000 if m <= 999 else None


def fee_per(price: float, coef: float | None) -> float:
    """Taker fee per contract, in contract units (multiply by CONTRACT for dollars)."""
    return 0.0 if not coef else coef * price * (1 - price)


def ev_at(p: float, price: float, coef: float | None) -> float:
    """Expected return per dollar for P(win | no push) = p, buying at price (fee included)."""
    c = price + fee_per(price, coef)
    return p / c - 1


def kelly(p: float, price: float, coef: float | None) -> float:
    c = price + fee_per(price, coef)
    return max(0.0, (p - c) / (1 - c)) if c < 1 else 0.0


def max_price_for(p: float, coef: float | None, min_ev: float, start: float, cap: float) -> float | None:
    """Highest grid price >= start (and <= cap) whose EV is still >= min_ev: the IOC limit."""
    best, x = None, start
    while x is not None and x <= cap + 1e-9:
        if ev_at(p, x, coef) >= min_ev:
            best = x
        else:
            break
        x = grid_up(x)
    return best


def walk_book(levels: list[dict], limit: float, qty: int) -> tuple[int, float]:
    """Simulated IOC buy: levels = the OPPOSITE outcome's bids [{price, qty}] best first. Buying at a means matching a
    bid at 1 - a, so a level fills when 1 - bid <= limit. Returns (filled contracts, average price paid)."""
    got, spent = 0, 0.0
    for lv in levels:
        a = round(1 - float(lv["price"]), 3)
        if a > limit + 1e-9 or got >= qty:
            break
        take = min(int(lv["qty"]), qty - got)
        got += take
        spent += take * a
    return got, (spent / got if got else 0.0)


# ------------------------------------------------------------------------------------------------ NOVIG-V3 signing
def canonical_query(raw: str) -> str:
    if not raw:
        return ""
    pairs = []
    for tok in raw.split("&"):
        name, _, value = tok.partition("=")
        pairs.append((quote(unquote(name), safe="-._~"), quote(unquote(value), safe="-._~")))
    pairs.sort(key=lambda kv: (kv[0].encode(), kv[1].encode()))
    return "&".join(f"{k}={v}" for k, v in pairs)


def string_to_sign(ts: int, method: str, path: str, query: str, body: bytes) -> str:
    return "\n".join(["NOVIG-V3", str(ts), method.upper(), path, canonical_query(query), hashlib.sha256(body).hexdigest()])


def sign(private_pem: str, sts: str) -> str:
    from cryptography.hazmat.primitives import hashes, serialization
    from cryptography.hazmat.primitives.asymmetric import ec, ed25519
    key = serialization.load_pem_private_key(private_pem.encode(), password=None)
    if isinstance(key, ed25519.Ed25519PrivateKey):
        sig = key.sign(sts.encode())
    else:
        sig = key.sign(sts.encode(), ec.ECDSA(hashes.SHA256()))       # DER, as Novig expects for P-256
    return base64.b64encode(sig).decode()


class Client:
    """Signed v3 client. Keys: NOVIG_KEY_ID + NOVIG_PRIVATE_KEY (PEM text) for env NOVIG_ENV (default paper)."""

    def __init__(self, env: str, key_id: str | None = None, private_pem: str | None = None):
        self.env, self.host = env, HOSTS[env]
        self.key_id = key_id or os.environ.get("NOVIG_KEY_ID", "").strip()
        self.pem = (private_pem or os.environ.get("NOVIG_PRIVATE_KEY", "")).replace("\\n", "\n").strip() + "\n"
        self.s = requests.Session()

    @property
    def ready(self) -> bool:
        return bool(self.key_id and "PRIVATE KEY" in self.pem)

    def req(self, method: str, path: str, params: dict | None = None, body: dict | None = None, timeout: int = 20):
        q = urlencode(params or {}, doseq=True)
        raw = json.dumps(body, separators=(",", ":")).encode() if body is not None else b""
        ts = int(time.time() * 1000)
        h = {"Novig-Key-Id": self.key_id, "Novig-Timestamp": str(ts),
             "Novig-Signature": sign(self.pem, string_to_sign(ts, method, path, q, raw))}
        if body is not None:
            h["Content-Type"] = "application/json"
        r = self.s.request(method, f"{self.host}{path}" + (f"?{q}" if q else ""), data=raw or None, headers=h, timeout=timeout)
        try:
            data = r.json()
        except ValueError:
            data = {"text": r.text[:300]}
        return r.status_code, data


# ------------------------------------------------------------------------------------------------ public catalog
def public_markets(host: str, starts_before_ms: int, session: requests.Session | None = None) -> list[dict]:
    s = session or requests.Session()
    out, after = [], None
    for _ in range(20):
        p = {"league": "NBA", "eventStatus": "OPEN_PREGAME", "marketType": ",".join(ALL_TYPES),
             "startsBefore": starts_before_ms, "limit": 5000}
        if after:
            p["after"] = after
        r = s.get(f"{host}/v3/public/catalog/markets", params=p, timeout=60)
        r.raise_for_status()
        d = r.json()
        out += d.get("items", [])
        after = d.get("next")
        if not after:
            break
    return out


def public_events(host: str, session: requests.Session | None = None) -> dict[str, str]:
    s = session or requests.Session()
    r = s.get(f"{host}/v3/public/catalog/events", params={"league": "NBA", "limit": 500}, timeout=30)
    r.raise_for_status()
    return {e["eventId"]: e.get("description") for e in r.json().get("items", [])}


def public_book(host: str, market_id: str, session: requests.Session | None = None) -> dict:
    s = session or requests.Session()
    r = s.get(f"{host}/v3/public/catalog/markets/{market_id}/book", params={"depth": 20}, timeout=20)
    r.raise_for_status()
    return r.json()


def parse_market(m: dict) -> dict | None:
    """One catalog market -> flat row (None if not a supported player prop)."""
    t = m.get("marketType", "")
    base = t.removesuffix("_PROTECTED")
    if base not in TYPES or m.get("strike") is None:
        return None
    strike = float(m["strike"])
    desc = m.get("description") or ""
    suffix = f" {m['strike']} {t}"
    name = desc[: -len(suffix)] if desc.endswith(suffix) else desc.rsplit(" ", 2)[0]
    o = {x.get("side"): x for x in m.get("outcomes", [])}
    ov, un = o.get("OVER"), o.get("UNDER")
    if not ov or not un:
        return None
    bid = lambda x: float(x["bid"]["price"]) if x.get("bid") else None
    bq = lambda x: int(x["bid"]["qty"]) if x.get("bid") else None
    fee = m.get("fee") or {}
    coef = lambda k: float(fee[k]["coefficient"]) if fee.get(k) else None
    return {"market_id": m["marketId"], "event_id": m["eventId"], "novig_type": t, "protected": t.endswith("_PROTECTED"),
            "market": TYPES[base], "strike": strike, "player_name": name.strip(),
            "starts_utc": dt.datetime.fromtimestamp(m["startsTs"] / 1000, dt.timezone.utc).isoformat() if m.get("startsTs") else None,
            "over_outcome": ov["outcomeId"], "under_outcome": un["outcomeId"], "fee_pre": coef("preGame"), "fee_live": coef("live"),
            "status": m.get("status"), "over_bid": bid(ov), "over_bid_qty": bq(ov), "under_bid": bid(un), "under_bid_qty": bq(un),
            "over_last": float(ov["last"]) if ov.get("last") else None,
            "volume": m.get("volume"), "open_interest": m.get("openInterest")}


QUOTE_COLS = ("over_bid", "over_bid_qty", "under_bid", "under_bid_qty", "status")


def sides(r: dict) -> list[dict]:
    """The two buyable sides of a market row: ask = 1 - opposite bid."""
    out = []
    for side, opp in (("over", "under"), ("under", "over")):
        b = r.get(f"{opp}_bid")
        if b is None or (isinstance(b, float) and math.isnan(b)):
            continue
        out.append({"side": side, "ask": round(1 - float(b), 3), "ask_qty": r.get(f"{opp}_bid_qty"),
                    "outcome_id": r[f"{side}_outcome"]})
    return out


# ------------------------------------------------------------------------------------------------ the run
def run(now: dt.datetime | None = None, et_date: dt.date | None = None) -> str:
    """Collect + evaluate + bot + grade. Returns a Markdown line for the lines.yml summary; never raises."""
    from nbaprops import db
    now = now or dt.datetime.now(dt.timezone.utc)
    day = et_date or now.astimezone(ET).date()
    try:
        if not db.exists("novig_markets"):
            return "Novig: tables missing (run sql/085)."
    except Exception as e:                                    # noqa: BLE001
        return f"Novig: skipped ({type(e).__name__})."
    rec = {"run_at": now.isoformat(), "et_date": str(day), "status": "ok"}
    try:
        msg, info = _run(now, day)
        rec.update(info)
        return msg
    except Exception as e:                                    # noqa: BLE001
        log.exception("novig run failed")
        rec.update(status="failed", error=f"{type(e).__name__}: {str(e)[:300]}")
        return f"Novig: failed ({type(e).__name__}: {str(e)[:120]}); retried next run."
    finally:
        try:
            import pandas as pd
            db.upsert("novig_runs", pd.DataFrame([rec]), "run_at")
        except Exception:                                     # noqa: BLE001
            log.exception("novig_runs write failed")


def _board(day) -> "pd.DataFrame":
    import pandas as pd
    from nbaprops import db
    from nbaprops.crosswalk import norm_name
    b = db.select("store_edges", "game_id,tip_utc,player_key,player_name,p_play,confidence,injury_status",
                  {"game_date": f"eq.{day}", "book": "neq.prizepicks"})
    if b.empty:
        return b
    b = b.dropna(subset=["player_key"]).drop_duplicates(["game_id", "player_key"])
    b["nm"] = b.player_name.map(norm_name)
    b["tip"] = pd.to_datetime(b.tip_utc, utc=True, format="ISO8601")
    return b


def _run(now: dt.datetime, day: dt.date) -> tuple[str, dict]:
    import pandas as pd
    from nbaprops import db
    from nbaprops.crosswalk import norm_name
    s = requests.Session()
    end = dt.datetime.combine(day + dt.timedelta(days=1), dt.time(6), ET)       # today's slate (late tips included)
    raw = public_markets(HOSTS["production"], int(end.timestamp() * 1000), s)
    rows = [r for r in (parse_market(m) for m in raw) if r]
    if not rows:
        return "Novig: no open NBA prop markets.", {"n_markets": 0}
    evs = public_events(HOSTS["production"], s)
    M = pd.DataFrame(rows)
    M["event_desc"] = M.event_id.map(evs)
    M["et_date"] = str(day)
    M["starts"] = pd.to_datetime(M.starts_utc, utc=True, format="ISO8601")

    B = _board(day)
    M["player_key"], M["game_id"] = None, None
    if len(B):
        M["nm"] = M.player_name.map(norm_name)
        J = M.reset_index().merge(B[["nm", "player_key", "game_id", "tip"]], on="nm", how="left", suffixes=("_x", ""))
        J = J[J.tip.isna() | ((J.starts - J.tip).abs() <= pd.Timedelta(hours=3))].drop_duplicates("index").set_index("index")
        M.loc[J.index, "player_key"] = J.player_key
        M.loc[J.index, "game_id"] = J.game_id
        M = M.drop(columns=["nm"])
    unmatched = sorted(set(M.loc[M.player_key.isna(), "player_name"]))[:40]

    # ---- change-only quote history (closing window: every row)
    old = db.select("novig_markets", "market_id," + ",".join(QUOTE_COLS), {"et_date": f"eq.{day}"})
    oldm = {r["market_id"]: r for r in old.to_dict("records")} if len(old) else {}
    mins = (M.starts - now).dt.total_seconds() / 60
    def changed(r) -> bool:
        o = oldm.get(r["market_id"])
        if o is None:
            return True
        for c in QUOTE_COLS:
            a, b = r.get(c), o.get(c)
            na, nb = a is None or (isinstance(a, float) and math.isnan(a)), b is None or (isinstance(b, float) and math.isnan(b))
            if na != nb or (not na and a != b):
                return True
        return False
    recs = M.drop(columns=["starts"]).to_dict("records")
    closing = (mins <= 30).tolist()
    Q = [dict({k: r[k] for k in ("market_id", "over_bid", "over_bid_qty", "under_bid", "under_bid_qty", "over_last",
                                 "volume", "open_interest", "status")}, fetched_at=now.isoformat(), is_closing=bool(cl))
         for r, cl in zip(recs, closing) if cl or changed(r)]
    up = M.drop(columns=["starts"]).assign(last_seen=now.isoformat())
    db.upsert("novig_markets", up, "market_id")
    if Q:
        db.insert_ignore("novig_quotes", pd.DataFrame(Q), "id")

    # ---- evaluate: v2 fair at each strike, after the taker fee
    E = M[M.player_key.notna() & (mins > 0)].copy()
    E["mins"] = mins[E.index]
    priced = _price(E)
    ev_rows = []
    for r in priced:
        for sd in sides(r):
            p_over_m, p_over_f = r.get("model_p"), r.get("fair")
            pm = None if p_over_m is None else (p_over_m if sd["side"] == "over" else 1 - p_over_m)
            pf = None if p_over_f is None else (p_over_f if sd["side"] == "over" else 1 - p_over_f)
            if not (0 < sd["ask"] < 1) or pf is None:
                continue
            fee = fee_per(sd["ask"], r.get("fee_pre"))
            ev = None if pm is None else ev_at(pm, sd["ask"], r.get("fee_pre"))
            evf = ev_at(pf, sd["ask"], r.get("fee_pre"))
            sd.update(r=r, pm=pm, pf=pf, fee=fee, ev=ev, ev_fair=evf)
            if max(ev or -1, evf) >= 0:
                ev_rows.append({"run_at": now.isoformat(), "et_date": str(day), "market_id": r["market_id"], "game_id": r["game_id"],
                                "player_key": r["player_key"], "market": r["market"], "strike": r["strike"], "protected": r["protected"],
                                "side": sd["side"], "ask": sd["ask"], "ask_qty": sd["ask_qty"], "fee": fee, "fair": pf, "model_p": pm,
                                "push": r.get("push"), "n_books": r.get("n_books"), "ev": ev, "ev_fair": evf, "mins_to_tip": r["mins"]})
            r.setdefault("_sides", []).append(sd)
    if ev_rows:
        db.insert_ignore("novig_evals", pd.DataFrame(ev_rows), "id")

    bot = bot_step(now, day, priced, B, s)
    graded = grade(now)
    info = {"n_markets": len(M), "n_matched": int(M.player_key.notna().sum()), "n_quotes": len(Q), "n_evals": len(ev_rows),
            "unmatched": unmatched, "bot": bot}
    n_pos = sum(1 for x in ev_rows if (x["ev"] or -1) >= 0.045)
    msg = (f"Novig: {len(M)} prop markets ({info['n_matched']} matched to our board), {len(Q)} quote changes, "
           f"{len(priced)} priced, {n_pos} sides >= 4.5% EV after fee. Bot ({bot.get('env')}): {bot.get('summary')}"
           + (f"; graded {graded}" if graded else ""))
    return msg, info


def _price(E) -> list[dict]:
    """public.novig_fair in chunks (time-boxed): adds fair / model_p / push / n_books (OVER side, | no push)."""
    from nbaprops import db
    if E.empty:
        return []
    E = E.copy()
    # ~9,500 markets a day (every alt strike): price only sides someone could buy at 0.20-0.85, protected (the bot's
    # markets) first, then two-sided quotes; the rest is kept in novig_quotes for later research
    band = lambda a: (a >= 0.20) & (a <= 0.85)
    ao, au = 1 - E.under_bid.astype(float), 1 - E.over_bid.astype(float)
    E = E[band(ao) | band(au)]
    E["_pri"] = E.protected.astype(int) * 4 + (E.over_bid.notna() & E.under_bid.notna()).astype(int) * 2
    E = E.sort_values(["_pri", "mins"], ascending=[False, True])
    recs = E.to_dict("records")
    out, t0, CH = [], time.time(), 80
    for i in range(0, len(recs), CH):
        if time.time() - t0 > TIME_BOX:
            log.warning("novig_fair time box hit after %d of %d markets", i, len(recs))
            break
        part = recs[i:i + CH]
        items = [{"i": j, "g": r["game_id"], "p": r["player_key"], "m": r["market"], "l": r["strike"]} for j, r in enumerate(part)]
        try:
            res = db.rpc("novig_fair", p_items=items, p_close=False)
        except Exception as e:                                # noqa: BLE001
            log.warning("novig_fair chunk failed: %s", e)
            continue
        for x in res:
            r = part[x["i"]]
            r.update(fair=x.get("fair"), model_p=x.get("model_p"), push=x.get("push"), n_books=x.get("n_books"))
            out.append(r)
    return out


# ------------------------------------------------------------------------------------------------ bot
def bot_step(now, day, priced: list[dict], B, session) -> dict:
    import pandas as pd
    from nbaprops import db
    cfg = db.select("novig_bot_config", "*", {"id": "eq.1"})
    if cfg.empty:
        return {"env": "-", "summary": "no config row"}
    c = cfg.iloc[0].to_dict()
    env = c["env"]
    if not c["enabled"]:
        return {"env": env, "summary": "disabled (novig_bot_config.enabled = false)"}
    if env == "production" and os.environ.get("NOVIG_ALLOW_PRODUCTION") != "yes":
        return {"env": env, "summary": "production blocked: NOVIG_ALLOW_PRODUCTION is not 'yes'"}
    client = None
    if env in ("paper", "production"):
        client = Client(env)
        if not client.ready:
            return {"env": env, "summary": "no NOVIG_KEY_ID / NOVIG_PRIVATE_KEY: nothing sent"}

    O = db.select("novig_bot_orders", "*", {"env": f"eq.{env}"})
    pnl = float(O.pnl.fillna(0).sum()) if len(O) else 0.0
    bank = float(c["bankroll"]) + pnl
    risk = lambda df: float((df.cost + df.fee).sum()) if len(df) else 0.0
    today = O[O.et_date.astype(str) == str(day)] if len(O) else O
    open_ = O[O.result == "open"] if len(O) else O
    day_risk, open_risk = risk(today), risk(open_)
    game_risk = today.assign(r=today.cost + today.fee).groupby("game_id").r.sum().to_dict() if len(today) else {}
    held = set(zip(today.game_id, today.player_key)) if len(today) else set()
    gates = B.set_index(["game_id", "player_key"])[["p_play", "confidence", "injury_status"]].to_dict("index") if len(B) else {}

    skips: dict[str, int] = {}
    def skip(why):
        skips[why] = skips.get(why, 0) + 1
    cands = []
    for r in priced:
        for sd in r.get("_sides", []):
            g = gates.get((r["game_id"], r["player_key"]), {})
            ask = sd["ask"]
            if c["protected_only"] and not r["protected"]:
                skip("not protected"); continue
            if r["mins"] < c["min_mins_to_tip"]:
                skip("too close to tip"); continue
            if not (c["min_price"] <= ask <= c["max_price"]):
                skip("price band"); continue
            if sd["pm"] is None or (r.get("n_books") or 0) < c["min_books"]:
                skip("few books / no model"); continue
            inj = g.get("injury_status")
            on_report = isinstance(inj, str) and inj.strip() not in ("", "Available")
            if (g.get("p_play") or 0) < c["min_pplay"] or g.get("confidence") == "low" or on_report:
                skip("player gate"); continue
            if sd["ev"] < c["min_ev"]:
                skip("ev"); continue
            if sd["ev_fair"] < c["min_ev_fair"]:
                skip("market fair says no"); continue
            if sd["pf"] - (ask + sd["fee"]) > c["max_gap"]:
                skip("too good vs consensus (stale/news)"); continue
            cands.append((sd["ev"], r, sd))
    cands.sort(key=lambda x: -x[0])

    placed, out_rows, seen = [], [], set()
    for ev, r, sd in cands:
        k = (r["game_id"], r["player_key"])
        if k in held or k in seen:
            skip("one per player"); continue
        if len(placed) >= c["max_orders_per_run"]:
            skip("max orders per run"); continue
        coef = r.get("fee_pre")
        f_star = kelly(sd["pm"], sd["ask"], coef)
        stake = bank * min(c["kelly_frac"] * f_star, c["max_stake_pct"])
        room = min(bank * c["daily_risk_pct"] - day_risk, bank * c["max_open_pct"] - open_risk,
                   bank * c["max_game_pct"] - game_risk.get(r["game_id"], 0.0))
        stake = min(stake, room)
        if stake < c["min_order_dollars"]:
            skip("risk caps / stake too small"); continue
        limit = max_price_for(sd["pm"], coef, c["min_ev"], sd["ask"], c["max_price"])
        if limit is None:
            skip("no limit price"); continue
        qty = int(stake / ((limit + fee_per(limit, coef)) * CONTRACT))
        if qty < 1:
            skip("qty < 1"); continue
        dec = {"ask": sd["ask"], "ask_qty": sd["ask_qty"], "fee_coef": coef, "fair": sd["pf"], "model_p": sd["pm"],
               "push": r.get("push"), "n_books": r.get("n_books"), "ev": sd["ev"], "ev_fair": sd["ev_fair"], "kelly": f_star,
               "stake": stake, "bankroll": bank, "mins_to_tip": r["mins"], "limit_ev": ev_at(sd["pm"], limit, coef)}
        row = {"env": env, "created_at": now.isoformat(), "et_date": str(day), "game_id": r["game_id"],
               "tip_utc": r.get("starts_utc"), "player_key": r["player_key"], "player_name": r["player_name"], "market": r["market"],
               "side": sd["side"], "strike": r["strike"], "market_id": r["market_id"], "outcome_id": sd["outcome_id"],
               "protected": r["protected"], "decision": dec, "limit_price": limit, "qty_req": qty, "client_id": str(uuid.uuid4())}
        try:
            row.update(_execute(env, client, r, sd, limit, qty, coef, row["client_id"], session))
        except Exception as e:                                # noqa: BLE001
            row.update(status="error", raw={"error": f"{type(e).__name__}: {str(e)[:300]}"})
        spent = row.get("cost", 0) + row.get("fee", 0)
        day_risk += spent; open_risk += spent
        game_risk[r["game_id"]] = game_risk.get(r["game_id"], 0.0) + spent
        seen.add(k)
        if row.get("filled_qty", 0) > 0 or row["status"] in ("placed", "error"):
            held.add(k)
        out_rows.append(row)
        placed.append(row)
        if (row.get("raw") or {}).get("code") == 451:     # location / geolocation refused (e.g. home in CT): stop this run
            skip("location blocked (451): stopped")
            break
    if out_rows:
        db.insert_ignore("novig_bot_orders", pd.DataFrame(out_rows), "client_id")
    n_fill = sum(1 for x in out_rows if x.get("filled_qty", 0) > 0)
    cost = sum(x.get("cost", 0) + x.get("fee", 0) for x in out_rows)
    return {"env": env, "bankroll": round(bank, 2), "candidates": len(cands), "orders": len(out_rows), "filled": n_fill,
            "cost": round(cost, 2), "skips": skips,
            "summary": f"{len(cands)} candidates, {len(out_rows)} orders, {n_fill} filled (${cost:.2f}), bankroll ${bank:,.2f}"}


def _execute(env, client, r, sd, limit, qty, coef, client_id, session) -> dict:
    """shadow: walk the real book's depth. paper/production: IOC order, then read its fills."""
    if env == "shadow":
        book = public_book(HOSTS["production"], r["market_id"], session)
        opp = r["under_outcome"] if sd["side"] == "over" else r["over_outcome"]
        got, avg = walk_book((book.get("orders") or {}).get(opp, []), limit, qty)
        fee = fee_per(avg, coef) * got * CONTRACT if got else 0.0
        return {"status": "sim" if got else "unfilled", "filled_qty": got, "cost": round(avg * got * CONTRACT, 5),
                "fee": round(fee, 5), "raw": {"book_seq": book.get("seq"), "avg_price": avg}}
    outcome = sd["outcome_id"]
    if env == "paper":                                    # paper has its own ids: find the same market by description
        outcome = _paper_outcome(client, r, sd["side"])
        if outcome is None:
            return {"status": "rejected", "raw": {"error": "market not on paper"}}
    code, d = client.req("POST", "/v3/orders", body={"outcomeId": outcome, "price": f"{limit:.3f}", "qty": qty,
                                                    "tif": "IOC", "clientId": client_id})
    if code != 201:
        return {"status": "rejected", "raw": {"code": code, "body": d}}
    oid = d.get("orderId")
    fills = []
    for _ in range(5):                                    # IOC settles at once; give the matcher a moment
        time.sleep(1.5)
        c2, f = client.req("GET", "/v3/portfolio/fills", params={"order": oid})
        fills = (f.get("items") if isinstance(f, dict) else f) or []
        if c2 == 200 and fills:
            break
    got = sum(int(x.get("qty", 0)) for x in fills)
    cost = sum(float(x.get("cost", 0)) for x in fills)
    fee = sum(float(x.get("fee") or 0) for x in fills)
    return {"order_id": oid, "status": "filled" if got >= qty else "partial" if got else "unfilled",
            "filled_qty": got, "cost": cost, "fee": fee, "raw": {"order": d, "fills": fills, "outcome": outcome}}


def _paper_outcome(client, r, side) -> str | None:
    code, d = client.req("GET", "/v3/catalog/markets", params={"league": "NBA", "marketType": r["novig_type"],
                                                              "eventStatus": "OPEN_PREGAME", "limit": 5000})
    if code != 200:
        return None
    for m in d.get("items", []):
        if m.get("description") == f"{r['player_name']} {m.get('strike')} {r['novig_type']}" and m.get("strike") is not None \
                and float(m["strike"]) == r["strike"]:
            for o in m.get("outcomes", []):
                if o.get("side") == side.upper():
                    return o["outcomeId"]
    return None


# ------------------------------------------------------------------------------------------------ grading + CLV
def grade(now) -> int:
    import pandas as pd
    from nbaprops import db
    n = 0
    try:
        n = int(db.rpc("novig_bot_grade") or 0)
    except Exception as e:                                    # noqa: BLE001
        log.warning("novig_bot_grade failed: %s", e)
    O = db.select("novig_bot_orders", "id,game_id,player_key,market,side,strike,market_id,tip_utc,cost,filled_qty",
                  {"close_fair": "is.null", "tip_utc": f"lt.{now.isoformat()}", "filled_qty": "gt.0",
                   "created_at": f"gte.{(now - dt.timedelta(days=3)).isoformat()}"})
    if O.empty:
        return n
    items = [{"i": i, "g": r.game_id, "p": r.player_key, "m": r.market, "l": r.strike} for i, r in enumerate(O.itertuples())]
    try:
        res = {x["i"]: x for x in db.rpc("novig_fair", p_items=items, p_close=True)}
    except Exception as e:                                    # noqa: BLE001
        log.warning("novig close fair failed: %s", e)
        return n
    for i, r in enumerate(O.itertuples()):
        x = res.get(i)
        if not x or x.get("fair") is None:
            continue
        cf = x["fair"] if r.side == "over" else 1 - x["fair"]
        q = db.select("novig_quotes", "over_bid,under_bid,fetched_at",
                      {"market_id": f"eq.{r.market_id}", "fetched_at": f"lt.{r.tip_utc}"}, order="fetched_at.desc")
        ca = None
        if len(q):
            b = q.iloc[0]["under_bid" if r.side == "over" else "over_bid"]
            ca = None if pd.isna(b) else round(1 - float(b), 3)
        paid = r.cost / (r.filled_qty * CONTRACT)
        db.update("novig_bot_orders", {"id": f"eq.{r.id}"}, {"close_fair": cf, "close_ask": ca, "clv": cf / paid - 1})
    return n
