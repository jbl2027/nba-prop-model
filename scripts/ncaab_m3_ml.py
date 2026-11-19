"""NCAAM M3b: moneyline edges (2026-11-19, user).
History (2023-26, closing prices: ESPN has no opening moneylines):
  A  spread vs moneyline consistency (model-free): win probability implied by the closing spread (logistic fit of
     home win on -spread, walk-forward) vs the moneyline's price; bet a side when EV at its price >= threshold.
  B  model at the close: logistic fit of home win on (-spread, model margin - market margin), walk-forward.
Live (this season, PropLine 10 AM ET -> Pinnacle close): fair margin = -spread_10am + a + w x (model - market) (the M3
  spread rule's fit on 2024-26), win probability = Phi(fair / sd); bet when EV at the best 10 AM price >= threshold.
  CLV = Pinnacle's closing no-vig probability for our side minus our price's implied probability.
    python -m scripts.ncaab_m3_ml   -> appended to reports/ncaab_m3.md"""
from __future__ import annotations

import sys
from pathlib import Path

import numpy as np
import pandas as pd
from scipy.stats import norm

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from scripts import ncaab_m3 as M3  # noqa: E402

imp = lambda p: np.where(p < 0, -p / (100 - p), 100 / (p + 100))
dec = lambda p: np.where(p > 0, 1 + p / 100, 1 + 100 / -p)


def logit_fit(X, y):
    from scipy.optimize import minimize
    X = np.c_[np.ones(len(X)), X]
    f = lambda b: -np.sum(y * (X @ b) - np.log1p(np.exp(X @ b)))
    return minimize(f, np.zeros(X.shape[1]), method="BFGS").x


def ml_bets(p_home, ph, pa, y, thr, extra=None):
    """p_home model prob; ph / pa American prices; y = home won (1/0). One side per game: the better EV."""
    evh = p_home * dec(ph) - 1; eva = (1 - p_home) * dec(pa) - 1
    side_h = evh >= eva
    ev = np.where(side_h, evh, eva)
    price = np.where(side_h, ph, pa)
    win = np.where(side_h, y == 1, y == 0)
    b = pd.DataFrame({"ev": ev, "price": price, "win": win, "home": side_h})
    if extra is not None:
        for k, v in extra.items():
            b[k] = np.asarray(v)
    b = b[b.ev >= thr].copy()
    b["profit"] = np.where(b.win, dec(b.price) - 1, -1.0)
    return b


def grade(b):
    if not len(b):
        return {"bets": 0}
    out = {"bets": len(b), "win %": round(100 * b.win.mean(), 1), "avg price": int(np.median(b.price)),
           "units": round(b.profit.sum(), 1), "ROI %": round(100 * b.profit.mean(), 1),
           "dogs %": round(100 * (b.price > 0).mean(), 0)}
    if "clv" in b:
        c = b.clv.dropna()
        out["CLV pp"] = round(100 * c.mean(), 2) if len(c) else None
        out["CLV+ %"] = round(100 * (c > 0).sum() / max(1, (c != 0).sum()), 1) if len(c) else None
    return out


def history() -> str:
    x = M3.frame()
    x = x[x.spread.notna() & x.ml_home.notna() & x.ml_away.notna() & (x.margin != 0) & (x.ml_home.abs() <= 5000) & (x.ml_away.abs() <= 5000)].copy()
    over = imp(x.ml_home.to_numpy()) + imp(x.ml_away.to_numpy())
    x = x[(over >= 1.0) & (over <= 1.10) & (x.ml_home.abs() <= 3000) & (x.ml_away.abs() <= 3000)].copy()   # sane two-way books only
    x["y"] = (x.margin > 0).astype(int)
    x["gapc"] = x.lgb_m + x.spread
    rows = []
    for S in (2024, 2025, 2026):
        tr, te = x[x.season.between(2023, S - 1)], x[x.season == S]
        if S == 2024:       # no earlier test-season model rows: fit on 2023 only
            tr = x[x.season == 2023]
        bA = logit_fit(-tr.spread.to_numpy()[:, None], tr.y.to_numpy())
        bB = logit_fit(np.c_[-tr.spread, tr.gapc], tr.y.to_numpy())
        pA = 1 / (1 + np.exp(-(bA[0] + bA[1] * -te.spread)))
        pB = 1 / (1 + np.exp(-(bB[0] + bB[1] * -te.spread + bB[2] * te.gapc)))
        for lab, p in (("A spread vs ML (model-free)", pA), ("B model at the close", pB)):
            for thr in (0.02, 0.05):
                b = ml_bets(p, te.ml_home.to_numpy(), te.ml_away.to_numpy(), te.y.to_numpy(), thr)
                rows.append({"rule": lab, "EV >=": f"{thr:.0%}", "season": S, **grade(b)})
        rows.append({"rule": "   (fit B: weight on model gap)", "season": S, "bets": round(bB[2] / bB[1], 3)})
    return ("\n## Moneylines, history (closing spread + closing moneyline, median across books; graded on wins)\n\n```\n"
            + pd.DataFrame(rows).to_string(index=False) + "\n```\n")


def live() -> str:
    d = ROOT / "data" / "ncaab"
    x = M3.frame()
    t = x[x.season == 2027]
    L = M3.live_lines(); L.columns = [f"{a}_{b}" for a, b in L.columns]
    ev, ln, xw = pd.read_parquet(d / "pl_events.parquet"), pd.read_parquet(d / "pl_lines.parquet"), pd.read_parquet(d / "pl_xwalk.parquet")
    g = pd.read_parquet(d / "ncaab_games.parquet")[["game_id", "home_id", "away_id", "tip_utc"]]
    ev = ev.assign(h=ev.home_team.map(xw.set_index("propline_name").espn_team_id)).merge(g, on="game_id")
    ev["flip"] = ev.h == ev.away_id
    m = ln[ln.book.isin(M3.BOOKS) & (ln.market == "ml") & ln.price_a.notna() & ln.price_b.notna() & ~ln.suspended.astype(bool)]
    m = m[(m.price_a.abs() <= 3000) & (m.price_b.abs() <= 3000)]
    ov = imp(m.price_a.to_numpy()) + imp(m.price_b.to_numpy())
    m = m[(ov >= 1.0) & (ov <= 1.10)].merge(ev[["propline_event_id", "game_id", "flip", "tip_utc"]], on="propline_event_id")
    m["fetched_at"] = pd.to_datetime(m.fetched_at, utc=True, format="ISO8601"); m["tip_utc"] = pd.to_datetime(m.tip_utc, utc=True, format="ISO8601")
    m = m[m.fetched_at < m.tip_utc]
    m["ph"] = np.where(m.flip, m.price_b, m.price_a); m["pa"] = np.where(m.flip, m.price_a, m.price_b)
    m["ten"] = (m.tip_utc.dt.tz_convert("America/New_York").dt.normalize() + pd.Timedelta(hours=10)).dt.tz_convert("UTC")
    s = m.sort_values("fetched_at")
    am = s[s.fetched_at <= s.ten].groupby(["game_id", "book"]).tail(1)
    best = am.groupby("game_id").agg(ph=("ph", "max"), pa=("pa", "max"), books=("book", "nunique"))
    pin = s[s.book == "pinnacle"].groupby("game_id").tail(1).set_index("game_id")
    ih, ia = imp(pin.ph), imp(pin.pa)
    pin_nv = pd.Series(ih / (ih + ia), index=pin.index)
    o = t.merge(L[["am_spread"]], left_on="game_id", right_index=True).merge(best, left_on="game_id", right_index=True)
    o = o[o.am_spread.notna() & (o.margin != 0)]
    a, w, sd = M3.fit(M3.market_rows(x[x.season.between(2024, 2026)], "spread"))
    fair = -o.am_spread + a + w * (o.lgb_m + o.am_spread)
    rows = []
    for lab, f in (("model rule (fair margin)", fair), ("market only (10 AM spread)", -o.am_spread)):
        p = norm.cdf(f / sd)
        cl = pin_nv.reindex(o.game_id).to_numpy()
        for thr in (0.02, 0.05, 0.10):
            b = ml_bets(p, o.ph.to_numpy(), o.pa.to_numpy(), (o.margin > 0).astype(int).to_numpy(), thr,
                        {"pin_home": cl})
            b["clv"] = np.where(b.home, b.pin_home, 1 - b.pin_home) - imp(b.price)
            rows.append({"rule": lab, "EV >=": f"{thr:.0%}", **grade(b)})
    return (f"\n## Moneylines, live this season (PropLine best price at 10 AM ET across sportsbooks, {len(o)} D1 games; "
            "CLV = Pinnacle closing no-vig for our side - our price's implied probability)\n\n```\n"
            + pd.DataFrame(rows).to_string(index=False) + "\n```\n")


if __name__ == "__main__":
    out = history() + live()
    print(out)
    with open(ROOT / "reports" / "ncaab_m3.md", "a", encoding="utf-8") as f:
        f.write(out)
