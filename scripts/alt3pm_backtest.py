"""Alt 3PM backtest (2026-11-11): is there value in the higher threes rungs ("3+", "4+", ...) by our Monte Carlo
distributions, and how did those prices move into the close?

    python -m scripts.alt3pm_backtest [--start 2026-10-30] [--end 2026-11-10]

Distributions: the morning run's projection_dists (live, run_kind 'live', from 2026-11-08) or the season-replay D
morning runs (data/season_replay/D, knowable-then data) before that. Offers: each (book, rung) 3PM alt line
(prop_alt_lines: sportsbook milestones "k+ threes" = over k - 0.5; Hard Rock / PrizePicks alternates) at its latest
price fetched at or before the morning as-of. Model P(X >= k) from the survival window (raw simulation: milestones
have no under price, so there is no no-vig to blend with; a market-shrunk version blends 40/60 with the book's implied
probability, vig included, which is conservative). Graded on the box score (did not play / DQ excluded), 1 unit at the
offer's price. CLV = that rung's last price before tip at the same book vs the bet price (implied probability up =
the price shortened toward our side). Report -> reports/alt3pm_backtest.md.
"""
from __future__ import annotations

import argparse
import datetime as dt
import json
from pathlib import Path

import numpy as np
import pandas as pd

from nbaprops import db
from scripts import m8_replay as m
from scripts import season_replay as sr

ROOT = Path(__file__).resolve().parents[1]
LIVE_FROM = dt.date(2026, 11, 8)
SI = 4                                           # fg3m index in simulate.STATS


def implied(p: float) -> float:
    return 100.0 / (p + 100.0) if p > 0 else -p / (-p + 100.0)


def payout(p: float) -> float:
    return p / 100.0 if p > 0 else 100.0 / -p


def survival(sf_lo, sf_n, sf_off, sf, k: int) -> float:
    lo, n, off = int(sf_lo[SI]), int(sf_n[SI]), int(sf_off[SI])
    if k < lo:
        return 1.0
    if k >= lo + n:
        return 0.0
    return float(sf[off + k - lo]) / 10000.0


def runs(days: list[dt.date]) -> tuple[pd.DataFrame, pd.DataFrame]:
    """Morning projections (game, player, as-of, tip) and their distributions for every date."""
    out_dir = ROOT / "data" / "season_replay"
    projs, dists = [], []
    rep = [d for d in days if d < LIVE_FROM]
    if rep:
        p = sr.load_proj(out_dir, "D", rep)
        d = m.load(out_dir, "D", rep, "projection_dists")
        d = d[d["run_id"].isin(set(p["run_id"]))].copy()
        for c in ("sf_lo", "sf_n", "sf_off", "sf"):
            d[c] = d[c].map(lambda v: json.loads(v) if isinstance(v, str) else list(v))
        projs.append(p[["run_id", "game_id", "player_key", "player_name", "game_date", "asof_utc", "tip_utc", "p_play", "confidence"]])
        dists.append(d[["run_id", "game_id", "player_key", "sf_lo", "sf_n", "sf_off", "sf"]])
    live = [d for d in days if d >= LIVE_FROM]
    for d in live:
        p = db.select("projections", "run_id,game_id,player_key,player_name,game_date,asof_utc,tip_utc,p_play,confidence",
                      {"game_date": f"eq.{d}", "run_kind": "eq.live", "mode": "eq.morning"})
        if not len(p):
            continue
        p = p.sort_values("asof_utc").drop_duplicates(["game_id", "player_key"], keep="last")
        rid = sorted(set(p["run_id"]))
        x = pd.concat([db.select("projection_dists", "run_id,game_id,player_key,sf_lo,sf_n,sf_off,sf",
                                 {"run_id": f"eq.{r}"}) for r in rid], ignore_index=True)
        projs.append(p)
        dists.append(x)
    return pd.concat(projs, ignore_index=True), pd.concat(dists, ignore_index=True)


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--start", type=dt.date.fromisoformat, default=dt.date(2026, 10, 30))
    ap.add_argument("--end", type=dt.date.fromisoformat, default=dt.date(2026, 11, 10))
    a = ap.parse_args()
    from dotenv import load_dotenv
    load_dotenv(ROOT / ".env")
    days = sr.dates(a.start, a.end)
    proj, dists = runs(days)
    proj["asof_utc"] = pd.to_datetime(proj["asof_utc"], utc=True)
    proj["tip_utc"] = pd.to_datetime(proj["tip_utc"], utc=True)
    base = proj.merge(dists, on=["run_id", "game_id", "player_key"])
    gids = sorted(set(base["game_id"].astype(str)))
    alts = pd.concat([db.select("prop_alt_lines", "game_id,book,market,kind,variant,player_key,line,over_price,under_price,"
                                "suspended,fetched_at", {"game_id": f"eq.{g}", "market": "eq.fg3m", "player_key": "not.is.null"})
                      for g in gids], ignore_index=True)
    alts["fetched_at"] = pd.to_datetime(alts["fetched_at"], utc=True)
    pg = sr.actuals(gids)
    pg = pg[~pg["did_not_play"].astype(bool) & (pd.to_numeric(pg["min"], errors="coerce") > 0) & ~pg["dq_flag"].astype(bool)]
    pg["player_key"] = pg["nba_player_id"].astype("Int64").astype(str).where(pg["nba_player_id"].notna(), "e:" + pg["espn_player_id"].astype(str))
    act = pg.set_index(["game_id", "player_key"])["fg3m"].astype(float)

    j = alts.merge(base[["game_id", "player_key", "player_name", "game_date", "asof_utc", "tip_utc", "p_play", "confidence",
                         "sf_lo", "sf_n", "sf_off", "sf"]], on=["game_id", "player_key"])
    key = ["game_id", "player_key", "book", "kind", "variant", "line"]
    j["variant"] = j["variant"].fillna("")
    at = j[(j["fetched_at"] <= j["asof_utc"]) & ~j["suspended"]].sort_values("fetched_at").drop_duplicates(key, keep="last")
    close = j[j["fetched_at"] < j["tip_utc"]].sort_values("fetched_at").drop_duplicates(key, keep="last")
    close = close.set_index(key)["over_price"].rename("close_price")
    at = at.join(close, on=key)
    rows = []
    for r in at.itertuples(index=False):
        if pd.isna(r.over_price) or abs(r.over_price) > 2000 or (r.game_id, r.player_key) not in act.index:
            continue
        k = int(round(r.line + 0.5))
        price = -119.0 if r.book == "prizepicks" else float(r.over_price)
        p_sim = survival(r.sf_lo, r.sf_n, r.sf_off, r.sf, k)
        imp = implied(price)
        p_shr = 0.4 * p_sim + 0.6 * imp
        x = float(act.loc[(r.game_id, r.player_key)])
        won = x >= k
        cp = r.close_price
        clv = None if pd.isna(cp) or r.book == "prizepicks" else implied(float(cp)) - implied(float(r.over_price))
        rows.append({"game_date": str(r.game_date), "player": r.player_name, "book": r.book, "kind": r.kind, "rung": k,
                     "price": price, "p_sim": p_sim, "p_shrunk": p_shr, "implied": imp,
                     "ev_sim": p_sim * payout(price) - (1 - p_sim), "ev_shrunk": p_shr * payout(price) - (1 - p_shr),
                     "won": won, "profit": payout(price) if won else -1.0, "clv_pp": clv, "p_play": r.p_play,
                     "confidence": r.confidence})
    b = pd.DataFrame(rows)
    # PrizePicks goblin / demon alts pay less / more than -119 and we have no real price for them: sportsbooks only
    b = b[(b["p_play"] >= 0.9) & (b["confidence"] != "low") & (b["book"] != "prizepicks")]

    def rec(x: pd.DataFrame) -> dict:
        if not len(x):
            return {"bets": 0}
        c = x["clv_pp"].dropna()
        return {"bets": len(x), "hit %": round(x["won"].mean() * 100, 1), "model P %": round(x["p_sim"].mean() * 100, 1),
                "implied %": round(x["implied"].mean() * 100, 1), "units": round(x["profit"].sum(), 1),
                "ROI %": round(x["profit"].mean() * 100, 1), "median price": int(x["price"].median()),
                "price moved our way %": round((c > 0).sum() / max((c != 0).sum(), 1) * 100, 1),
                "avg CLV pp": round(c.mean() * 100, 2) if len(c) else None}
    md = [f"# Alt 3PM backtest ({days[0]} to {days[-1]})\n",
          f"Morning-run Monte Carlo distributions (replay to {LIVE_FROM - dt.timedelta(days=1)}, live from {LIVE_FROM}); every 3PM "
          f"alt rung at each book at the morning as-of; real sportsbooks only (PrizePicks alts excluded: no real price), P(play) >= 0.9, not low confidence; 1 unit at the offer's price. "
          f"{len(b):,} player-rung-book offers, {b['player'].nunique()} players, {b['game_date'].nunique()} slates.\n",
          "\n## Calibration by rung (every offer): does the simulation's P(k+) match reality?\n",
          pd.DataFrame({f"{k}+": rec(g) for k, g in b.groupby("rung")}).T.to_string() + "\n"]
    for col, label in (("ev_sim", "raw simulation"), ("ev_shrunk", "simulation shrunk 40/60 toward the book's implied")):
        md.append(f"\n## Bets the model likes ({label})\n")
        t = {}
        for thr in (0.0, 0.05, 0.10, 0.20):
            t[f"EV >= {int(thr * 100)}%"] = rec(b[b[col] >= thr])
        md.append(pd.DataFrame(t).T.to_string() + "\n")
        g = b[b[col] >= 0.05]
        md.append(f"\nBy rung, EV >= 5% ({label}):\n\n" + pd.DataFrame({f"{k}+": rec(x) for k, x in g.groupby("rung")}).T.to_string() + "\n")
    best = b[b["ev_sim"] >= 0.05].sort_values(["game_date", "player", "rung", "price"], ascending=[True, True, True, False])
    best = best.drop_duplicates(["game_date", "player", "rung"])          # best price per player-rung (line shopping)
    md.append("\n## Best book per player-rung, raw EV >= 5% (one bet each)\n\n" +
              pd.DataFrame({f"{k}+": rec(x) for k, x in best.groupby("rung")}).T.to_string() + "\n")
    md.append("\nAll: " + json.dumps(rec(best)) + "\n")
    (ROOT / "reports" / "alt3pm_backtest.md").write_text("".join(md), encoding="utf-8")
    print("".join(md))


if __name__ == "__main__":
    main()
