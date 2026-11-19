"""NCAAM M3: betting rule at the OPENING number, walk-forward (docs/NCAAB_MODEL_PLAN.md).
Per market (spread, total): expected result vs the open = a + w x (model - open), fitted by OLS on earlier seasons with
opening lines only (test 2025 <- 2024; 2026 <- 2024-25; 2027 <- 2024-26). Win probability = Phi(edge / sd) with sd =
the training residual SD; bet when expected return at -110 >= ev_min (both sides priced -110: ESPN history has no spread
prices). Graded on the final score; CLV = points gained from the open to the close (positive = the close moved our way).
    python -m scripts.ncaab_m3 hist   -> reports/ncaab_m3.md (history part)
"""
from __future__ import annotations

import sys
from pathlib import Path

import numpy as np
import pandas as pd
from scipy.stats import norm

ROOT = Path(__file__).resolve().parents[1]
PAY = 100 / 110
BE = 110 / 210


def frame() -> pd.DataFrame:
    x = pd.read_parquet(ROOT / "data" / "ncaab" / "m2_preds.parquet")
    x = x[x.lgb_m.notna()].copy()
    x["mon"] = pd.to_datetime(x.game_date).dt.month
    return x


def market_rows(x: pd.DataFrame, kind: str) -> pd.DataFrame:
    if kind == "spread":
        o = x[x.open_spread.notna() & x.spread.notna()].copy()
        o["gap"] = o.lgb_m + o.open_spread                 # model home margin - market (open) home margin
        o["y"] = o.margin + o.open_spread                  # > 0 home covers the open
        o["clv_raw"] = o.open_spread - o.spread            # > 0 = the close moved toward the home side
    else:
        o = x[x.open_total.notna() & x.total_line.notna()].copy()
        o["gap"] = o.lgb_t - o.open_total
        o["y"] = o.total_pts - o.open_total                # > 0 over
        o["clv_raw"] = o.total_line - o.open_total         # > 0 = the close moved toward the over
    return o


def fit(tr: pd.DataFrame) -> tuple[float, float, float]:
    X = np.c_[np.ones(len(tr)), tr.gap]
    a, w = np.linalg.lstsq(X, tr.y, rcond=None)[0]
    sd = float((tr.y - a - w * tr.gap).std())
    return float(a), float(w), sd


def bets(o: pd.DataFrame, a: float, w: float, sd: float, ev_min: float) -> pd.DataFrame:
    e = a + w * o.gap
    p = norm.cdf(np.abs(e) / sd)
    b = o.assign(edge=e, p=p, ev=p * (1 + PAY) - 1)
    b = b[b.ev >= ev_min].copy()
    side = np.sign(b.edge)
    b["result"] = np.where(b.y == 0, 0.0, np.where(np.sign(b.y) == side, PAY, -1.0))
    b["clv"] = side * b.clv_raw
    return b


def grade(b: pd.DataFrame) -> dict:
    g = b[b.result != 0]
    return {"bets": len(b), "win %": round(100 * (g.result > 0).mean(), 1) if len(g) else None,
            "units": round(b.result.sum(), 1), "ROI %": round(100 * b.result.mean(), 1) if len(b) else None,
            "avg CLV pts": round(b.clv.mean(), 2) if len(b) else None,
            "CLV+ %": round(100 * (b.clv > 0).sum() / max(1, (b.clv != 0).sum()), 1)}


def walk(x: pd.DataFrame, kind: str, ev_min: float, months=None) -> tuple[pd.DataFrame, dict]:
    o = market_rows(x, kind)
    out, fits = [], {}
    for S in (2025, 2026, 2027):
        tr, te = o[o.season.between(2024, S - 1)], o[o.season == S]
        if months is not None:
            te = te[te.mon.isin(months)]
        a, w, sd = fit(tr)
        fits[S] = (round(a, 3), round(w, 3), round(sd, 2))
        out.append(bets(te, a, w, sd, ev_min))
    return pd.concat(out), fits


def hist() -> str:
    x = frame()
    md = ["# NCAAM M3: betting rule at the opening number (2026-11-19)\n\n",
          "Expected result vs the open = a + w x (model - open), fitted on earlier seasons only; bet when expected return "
          "at -110 >= threshold; one bet per game per market. 2024 is training only (no earlier opening lines).\n"]
    for kind in ("spread", "total"):
        rows = []
        for ev_min in (0.0, 0.02, 0.04, 0.06):
            b, fits = walk(x, kind, ev_min)
            for S, g in b.groupby("season"):
                rows.append({"EV >=": f"{ev_min:.0%}", "season": S, **grade(g)})
            rows.append({"EV >=": f"{ev_min:.0%}", "season": "2025-26", **grade(b[b.season.isin([2025, 2026])])})
        md += [f"\n## {kind.title()}s (fits a, w, sd by test season: {fits})\n\n```\n", pd.DataFrame(rows).to_string(index=False), "\n```\n"]
        b, _ = walk(x, kind, 0.02)
        bm = b[b.season.isin([2025, 2026])]
        mo = pd.DataFrame({m: grade(g) for m, g in bm.groupby("mon")}).T
        md += [f"\nEV >= 2%, 2025-26 by month:\n\n```\n", mo.to_string(), "\n```\n"]
        side = pd.DataFrame({s: grade(g) for s, g in bm.groupby(np.where(bm.edge > 0, "home/over", "away/under"))}).T
        md += [f"\nEV >= 2%, 2025-26 by side:\n\n```\n", side.to_string(), "\n```\n"]
    return "".join(md)


BOOKS = ("betonlineag", "betrivers", "bovada", "draftkings", "fanatics", "fanduel", "pinnacle", "thescorebet")


def live_lines() -> pd.DataFrame:
    """This season's PropLine snapshots (from 2026-11-05) per ESPN game: sportsbook median line at 10 AM ET on game day
    and at each book's first posting ('open'), Pinnacle's last pre-tip line ('close'; sportsbook median if no Pinnacle).
    Lines are put on ESPN's home team (PropLine flips some home / away)."""
    d = ROOT / "data" / "ncaab"
    ev, ln, xw = pd.read_parquet(d / "pl_events.parquet"), pd.read_parquet(d / "pl_lines.parquet"), pd.read_parquet(d / "pl_xwalk.parquet")
    g = pd.read_parquet(d / "ncaab_games.parquet")[["game_id", "home_id", "away_id", "tip_utc"]]
    mp = xw.set_index("propline_name").espn_team_id
    ev = ev.assign(h=ev.home_team.map(mp)).merge(g, on="game_id")
    ev["flip"] = ev.h == ev.away_id
    ln = ln[ln.book.isin(BOOKS) & ln.market.isin(["spread", "total"]) & ln.line.notna() & ~ln.suspended.astype(bool)]
    ln = ln.merge(ev[["propline_event_id", "game_id", "flip", "tip_utc"]], on="propline_event_id")
    ln["fetched_at"] = pd.to_datetime(ln.fetched_at, utc=True, format="ISO8601")
    ln["tip_utc"] = pd.to_datetime(ln.tip_utc, utc=True, format="ISO8601")
    ln = ln[ln.fetched_at < ln.tip_utc]
    ln.loc[(ln.market == "spread") & ln.flip, "line"] *= -1
    tip_et = ln.tip_utc.dt.tz_convert("America/New_York")
    ten = (tip_et.dt.normalize() + pd.Timedelta(hours=10)).dt.tz_convert("UTC")
    ln["ten"] = ten
    key = ["game_id", "market", "book"]
    s = ln.sort_values("fetched_at")
    am = s[s.fetched_at <= s.ten].groupby(key).tail(1)
    first = s.groupby(key).head(1)
    last = s.groupby(key).tail(1)
    out = {}
    for lab, f in (("am", am), ("first", first), ("close_all", last)):
        out[lab] = f.groupby(["game_id", "market"]).line.median()
    out["close_pin"] = last[last.book == "pinnacle"].set_index(["game_id", "market"]).line
    out["n_books_am"] = am.groupby(["game_id", "market"]).book.nunique()
    r = pd.DataFrame(out).reset_index()
    r["close"] = r.close_pin.fillna(r.close_all)
    return r.pivot(index="game_id", columns="market", values=["am", "first", "close", "n_books_am"])


def live(ev_min: float = 0.02) -> str:
    x = frame()
    L = live_lines()
    L.columns = [f"{a}_{b}" for a, b in L.columns]
    t = x[x.season == 2027].merge(L, left_on="game_id", right_index=True)
    md = [f"\n## Live check: this season's PropLine prices (2026-11-05 on, {len(t)} D1 games with the model)\n\n",
          "Bet line = sportsbook median at 10 AM ET on game day ('am') or at each book's first posting ('first'); close = "
          "Pinnacle's last pre-tip line. Same rule fits as the 2027 row above (fitted on 2024-26 ESPN opens), -110.\n\n```\n"]
    rows = []
    for kind in ("spread", "total"):
        o0 = market_rows(x[x.season.between(2024, 2026)], kind)
        a, w, sd = fit(o0)
        for at in ("am", "first"):
            o = t[t[f"{at}_{kind}"].notna() & t[f"close_{kind}"].notna()].copy()
            if kind == "spread":
                o["gap"] = o.lgb_m + o[f"{at}_spread"]; o["y"] = o.margin + o[f"{at}_spread"]
                o["clv_raw"] = o[f"{at}_spread"] - o.close_spread
            else:
                o["gap"] = o.lgb_t - o[f"{at}_total"]; o["y"] = o.total_pts - o[f"{at}_total"]
                o["clv_raw"] = o.close_total - o[f"{at}_total"]
            for lab, aa in (("with intercept", a), ("no intercept", 0.0)):
                b = bets(o, aa, w, sd, ev_min)
                rows.append({"market": kind, "bet at": at, "fit": lab, "games": len(o), **grade(b)})
    md += [pd.DataFrame(rows).to_string(index=False), "\n```\n"]
    return "".join(md)


if __name__ == "__main__":
    out = hist() + live()
    (ROOT / "reports" / "ncaab_m3.md").write_text(out, encoding="utf-8")
    print(out)
