"""M8 go-live check (2026-11-07): does switching the edges from projection gaps to Monte Carlo probabilities pick better
bets? Replays every morning run in the range under C (live model: M4 + M5 + M6) and D (C + NBAPROPS_SIM=on, which
stores projection_dists), then grades both edge rules on the real stored sportsbook lines and PRICES.

    python -m scripts.m8_replay --start 2026-10-20 --end 2026-11-06 [--grade-only]

Offers: each book's latest main line for the prop fetched at or before the run's as-of (knowable then), sides with a
price. Edge rules (as sql/007):
  C projection edge   side = sign(projection - line), strength = |projection - line| / v_edge_thresholds.proj_edge_min
  D probability edge  P(over) / P(under) from the stored survival window at that line (conditional on playing, push
                      mass split out), minus the book's no-vig probability (PrizePicks: minus the -119 break-even);
                      side = larger edge, strength = edge / 0.05
A prop is flagged when its best offer (highest strength) is >= 1x; it is graded at that offer's line and price (1 unit
risked; PrizePicks at -119). "Public list" = strength 1-4x, P(play) >= 0.9, not low confidence, one per player per day
by strength, top 10 a day (sql/027). CLV = the same book's closing line (last is_closing snapshot): line moved our way,
or same line and our side's no-vig probability rose. Calibration: D's P(over) at the consensus line vs the outcome,
against the market's no-vig probability (Brier score, reliability by decile).
"""
from __future__ import annotations

import argparse
import datetime as dt
import json
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

import numpy as np
import pandas as pd

from scripts import season_replay as sr

ROOT = Path(__file__).resolve().parents[1]
sr.VARIANTS["D"] = {**sr.VARIANTS["C"], "NBAPROPS_SIM": "on"}
STATS = ["min", "pts", "reb", "ast", "fg3m", "stl", "blk", "tov", "pra", "pr", "pa", "ra"]   # simulate.STATS order
PROB_MIN = 0.05
PP_FAIR = -119


def implied(p: float) -> float:
    return 100.0 / (p + 100.0) if p > 0 else -p / (-p + 100.0)


def payout(p: float) -> float:
    return p / 100.0 if p > 0 else 100.0 / -p


def load(out: Path, variant: str, days: list[dt.date], table: str) -> pd.DataFrame:
    frames = [pd.read_parquet(f) for d in days if (f := out / variant / str(d) / f"{table}.parquet").exists()]
    return pd.concat(frames, ignore_index=True) if frames else pd.DataFrame()


def all_lines(game_ids: list[str]) -> pd.DataFrame:
    from nbaprops import db
    out = []
    for i in range(0, len(game_ids), 10):
        out.append(db.select("prop_lines", "game_id,book,market,player_key,line,over_price,under_price,suspended,"
                             "is_closing,fetched_at",
                             {"game_id": f"in.({','.join(game_ids[i:i + 10])})", "player_key": "not.is.null"}))
    ln = pd.concat(out, ignore_index=True)
    ln["fetched_at"] = pd.to_datetime(ln["fetched_at"], utc=True)
    return ln


def survival(d: pd.Series, market: str, k: int) -> float:
    """P(X >= k) from a projection_dists row (window clip: below lo -> 1, past the window -> 0)."""
    s = STATS.index(market)
    lo, n, off = int(d["sf_lo"][s]), int(d["sf_n"][s]), int(d["sf_off"][s])
    if k < lo:
        return 1.0
    if k >= lo + n:
        return 0.0
    return float(d["sf"][off + k - lo]) / 10000.0


def offers(proj: pd.DataFrame, lines: pd.DataFrame) -> pd.DataFrame:
    """Each book's latest unsuspended main line per prop at or before the run's as-of, with both prices."""
    asof = proj[["game_id", "player_key", "asof_utc", "tip_utc"]].drop_duplicates(["game_id", "player_key"])
    ln = lines[~lines["suspended"]].merge(asof, on=["game_id", "player_key"])
    ln = ln[ln["fetched_at"] <= pd.to_datetime(ln["asof_utc"], utc=True)]
    ln = ln.sort_values("fetched_at").drop_duplicates(["game_id", "player_key", "market", "book"], keep="last")
    pp = ln["book"] == "prizepicks"
    ln.loc[pp, ["over_price", "under_price"]] = PP_FAIR
    return ln.dropna(subset=["over_price", "under_price"])


def closing(lines: pd.DataFrame) -> pd.DataFrame:
    c = lines[lines["is_closing"] & ~lines["suspended"]].sort_values("fetched_at")
    c = c.drop_duplicates(["game_id", "player_key", "market", "book"], keep="last")
    pp = c["book"] == "prizepicks"
    c.loc[pp, ["over_price", "under_price"]] = PP_FAIR
    return c[["game_id", "player_key", "market", "book", "line", "over_price", "under_price"]].rename(
        columns={"line": "c_line", "over_price": "c_over", "under_price": "c_under"})


def score(of: pd.DataFrame, proj: pd.DataFrame, dists: pd.DataFrame | None) -> pd.DataFrame:
    """Per offer: model side, strength, P(side) (D only)."""
    p = proj.drop_duplicates(["game_id", "player_key"]).set_index(["game_id", "player_key"])
    dd = dists.set_index(["game_id", "player_key"]) if dists is not None else None
    rows = []
    for r in of.itertuples(index=False):
        k = (r.game_id, r.player_key)
        if k not in p.index:
            continue
        pr = p.loc[k]
        io, iu = implied(r.over_price), implied(r.under_price)
        nv_o, nv_u = io / (io + iu), iu / (io + iu)
        if dd is None:
            gap = float(pr[f"proj_{r.market}"]) - r.line
            if gap == 0:
                continue
            side = "over" if gap > 0 else "under"
            strength, p_side = abs(gap) / sr.THRESH[r.market], None
        else:
            if k not in dd.index:
                continue
            d = dd.loc[k]
            is_int = float(r.line).is_integer()
            s_over = survival(d, r.market, int(np.floor(r.line)) + 1)           # P(X > line)
            s_line = survival(d, r.market, int(np.ceil(r.line)))                # P(X >= line)
            p_over, p_push = s_over, (s_line - s_over if is_int else 0.0)
            p_under = 1.0 - p_over - p_push
            base_o = io if r.book == "prizepicks" else nv_o
            base_u = iu if r.book == "prizepicks" else nv_u
            eo, eu = p_over - base_o, p_under - base_u
            side, edge = ("over", eo) if eo >= eu else ("under", eu)
            strength, p_side = edge / PROB_MIN, (p_over if side == "over" else p_under)
        rows.append({"game_id": r.game_id, "player_key": r.player_key, "market": r.market, "book": r.book,
                     "line": r.line, "price": r.over_price if side == "over" else r.under_price, "side": side,
                     "strength": strength, "p_side": p_side, "nv_side": nv_o if side == "over" else nv_u,
                     "p_play": float(pr["p_play"]), "confidence": pr["confidence"], "game_date": str(pr["game_date"])})
    return pd.DataFrame(rows)


def grade(sc: pd.DataFrame, act: pd.DataFrame, close: pd.DataFrame) -> pd.DataFrame:
    """Best offer per prop, flagged >= 1x, graded at its line and price; CLV vs that book's close."""
    best = sc.sort_values(["strength", "price"], ascending=False).drop_duplicates(["game_id", "player_key", "market"])
    best = best[best["strength"] >= 1].merge(act, on=["game_id", "player_key"])
    best["actual"] = [float(r[f"act_{r['market']}"]) for _, r in best.iterrows()]
    over = best["side"] == "over"
    best["result"] = np.where(best["actual"] == best["line"], "push",
                              np.where((best["actual"] > best["line"]) == over, "win", "loss"))
    best["units"] = np.where(best["result"] == "win", best["price"].map(payout),
                             np.where(best["result"] == "loss", -1.0, 0.0))
    best = best.merge(close, on=["game_id", "player_key", "market", "book"], how="left")

    def clv(r):
        if pd.isna(r["c_line"]):
            return np.nan
        if r["c_line"] != r["line"]:
            return float((r["c_line"] > r["line"]) == (r["side"] == "over"))
        io, iu = implied(r["c_over"]), implied(r["c_under"])
        c_side = (io if r["side"] == "over" else iu) / (io + iu)
        return np.nan if abs(c_side - r["nv_side"]) < 1e-9 else float(c_side > r["nv_side"])
    best["clv"] = best.apply(clv, axis=1)
    return best


def public(b: pd.DataFrame) -> pd.DataFrame:
    p = b[(b["strength"] <= 4) & (b["p_play"] >= 0.9) & (b["confidence"] != "low")]
    p = p.sort_values("strength", ascending=False).drop_duplicates(["game_date", "player_key"])
    return p.groupby("game_date").head(10)


def rec(b: pd.DataFrame) -> str:
    w, l, pu = (b["result"] == "win").sum(), (b["result"] == "loss").sum(), (b["result"] == "push").sum()
    if not w + l:
        return "| 0 | - | - | - | - |"
    c = b["clv"].dropna()
    roi = b["units"].sum() / (w + l) * 100
    return (f"| {len(b):,} | {w}-{l}{f'-{pu}' if pu else ''} ({w / (w + l) * 100:.1f}%) | {b['units'].sum():+.1f}u "
            f"({roi:+.1f}%) | {c.mean() * 100:.1f}% of {len(c):,} | {b['price'].median():+.0f} |")


def calibration(sc: pd.DataFrame, act: pd.DataFrame) -> str:
    """D's P(over) vs the market's no-vig P(over) at the same offers (one per prop: the consensus book closest to
    the median line), Brier and reliability."""
    s = sc.copy()
    s["p_over"] = np.where(s["side"] == "over", s["p_side"], np.nan)
    rows = sc.merge(act, on=["game_id", "player_key"])
    rows["actual"] = [float(r[f"act_{r['market']}"]) for _, r in rows.iterrows()]
    rows = rows[rows["actual"] != rows["line"]]
    rows["hit"] = ((rows["actual"] > rows["line"]) == (rows["side"] == "over")).astype(float)
    rows = rows[rows["book"] != "prizepicks"].drop_duplicates(["game_id", "player_key", "market"])
    out = ["| | props | model Brier | market (no-vig) Brier | model better |", "|---|---|---|---|---|"]
    for name, m in [("all", rows)] + [(k.upper(), g) for k, g in rows.groupby("market")]:
        bm, bk = ((m["p_side"] - m["hit"]) ** 2).mean(), ((m["nv_side"] - m["hit"]) ** 2).mean()
        out.append(f"| {name} | {len(m):,} | {bm:.4f} | {bk:.4f} | {'yes' if bm < bk else 'no'} |")
    rows["bin"] = pd.cut(rows["p_side"], [0, .3, .4, .45, .5, .55, .6, .7, 1.0])
    rel = rows.groupby("bin", observed=True).agg(n=("hit", "size"), model=("p_side", "mean"), actual=("hit", "mean"))
    out += ["", "Reliability (model's probability of the side it leans, vs how often that side won):", "",
            "| model P(side) | props | avg model P | actual hit rate |", "|---|---|---|---|"]
    out += [f"| {b} | {int(r.n):,} | {r.model * 100:.1f}% | {r.actual * 100:.1f}% |" for b, r in rel.iterrows()]
    return "\n".join(out)


def grade_all(out: Path, days: list[dt.date]) -> str:
    from nbaprops.pipeline.overnight import grade as overnight_grade
    pc, pd_ = sr.load_proj(out, "C", days), sr.load_proj(out, "D", days)
    dists = load(out, "D", days, "projection_dists")
    dists = dists[dists["run_id"].isin(set(pd_["run_id"]))].copy()
    for c in ("sf_lo", "sf_n", "sf_off", "sf"):                  # LocalStore keeps arrays as JSON text
        dists[c] = dists[c].map(lambda v: json.loads(v) if isinstance(v, str) else list(v))
    common = set(map(tuple, pc[["game_id", "player_key"]].values)) & set(map(tuple, pd_[["game_id", "player_key"]].values))
    pc = pc[[tuple(x) in common for x in pc[["game_id", "player_key"]].values]]
    pd_ = pd_[[tuple(x) in common for x in pd_[["game_id", "player_key"]].values]]
    gids = sorted(set(pc["game_id"].astype(str)))
    pg = sr.actuals(gids)
    g = overnight_grade(pc, pg, dt.datetime.now(dt.timezone.utc))
    act = g[g["played"] & ~g["dq_excluded"]][["game_id", "player_key"] + [f"act_{m}" for m in sr.MARKETS]]
    lines = all_lines(gids)
    close = closing(lines)
    same = (pc.set_index(["game_id", "player_key"])[[f"proj_{m}" for m in sr.MARKETS]].sort_index()
            .sub(pd_.set_index(["game_id", "player_key"])[[f"proj_{m}" for m in sr.MARKETS]].sort_index()).abs().max().max())
    ofc, ofd = offers(pc, lines), offers(pd_, lines)
    sc_c, sc_d = score(ofc, pc, None), score(ofd, pd_, dists)
    bc, bd = grade(sc_c, act, close), grade(sc_d, act, close)
    days_run = sorted(set(pc["game_date"].astype(str)))
    md = [f"# M8 go-live check: projection edges (C) vs Monte Carlo probability edges (D)\n",
          f"Morning-run replays {days_run[0]} to {days_run[-1]} ({len(days_run)} slates), knowable-then data only. "
          f"C = live model (M4 + M5 + M6); D = C + simulation. Same projections in both (max difference "
          f"{same:.4f}), so only the edge rule differs. {len(common):,} player-games; {len(dists):,} distributions.\n",
          "\nGraded at each flagged prop's best offer (line and price at flag time, 1 unit; PrizePicks at -119), "
          "pushes excluded from the hit rate. CLV = that book's closing line or no-vig price moved our way.\n",
          "\n## Flagged edges\n\n| rule | flagged props | W-L (hit %) | units (ROI) | beat the close | median price |\n"
          "|---|---|---|---|---|---|\n",
          f"| C projection edge (live today) {rec(bc)}\n", f"| D probability edge (M8) {rec(bd)}\n",
          "\n## Public list (top 10 a day: 1-4x, P(play) >= 0.9, not low confidence)\n\n"
          "| rule | props | W-L (hit %) | units (ROI) | beat the close | median price |\n|---|---|---|---|---|---|\n",
          f"| C {rec(public(bc))}\n", f"| D {rec(public(bd))}\n",
          "\n## Overlap\n\n"]
    kc = set(map(tuple, bc[["game_id", "player_key", "market", "side"]].values))
    kd = set(map(tuple, bd[["game_id", "player_key", "market", "side"]].values))
    md.append(f"Flagged by both (same side): {len(kc & kd):,}; C only: {len(kc - kd):,}; D only: {len(kd - kc):,}.\n\n")
    md.append("| subset | props | W-L (hit %) | units (ROI) | beat the close | median price |\n|---|---|---|---|---|---|\n")
    md.append(f"| both | {rec(bd[[tuple(x) in kc for x in bd[['game_id', 'player_key', 'market', 'side']].values]])[2:]}\n")
    md.append(f"| C only (dropped by M8) | {rec(bc[[tuple(x) not in kd for x in bc[['game_id', 'player_key', 'market', 'side']].values]])[2:]}\n")
    md.append(f"| D only (new with M8) | {rec(bd[[tuple(x) not in kc for x in bd[['game_id', 'player_key', 'market', 'side']].values]])[2:]}\n")
    md.append("\n## Per market, flagged edges\n\n| market | C | D |\n|---|---|---|\n")
    short = lambda b: rec(b).split("|")[2].strip() + ", " + rec(b).split("|")[3].strip()
    for m in sr.MARKETS:
        md.append(f"| {m.upper()} | {short(bc[bc['market'] == m])} | {short(bd[bd['market'] == m])} |\n")
    md.append("\n## Per day, flagged edges (units)\n\n| date | C | D |\n|---|---|---|\n")
    for d in days_run:
        md.append(f"| {d} | {bc[bc['game_date'] == d]['units'].sum():+.1f} ({(bc['game_date'] == d).sum()}) | "
                  f"{bd[bd['game_date'] == d]['units'].sum():+.1f} ({(bd['game_date'] == d).sum()}) |\n")
    md.append("\n## Calibration of D's probabilities (every offer, one per prop, sportsbooks)\n\n")
    md.append(calibration(sc_d, act) + "\n")
    return "".join(md)


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--start", type=dt.date.fromisoformat, required=True)
    ap.add_argument("--end", type=dt.date.fromisoformat, required=True)
    ap.add_argument("--out", default=str(ROOT / "data" / "season_replay"))
    ap.add_argument("--grade-only", action="store_true")
    ap.add_argument("--workers", type=int, default=3)
    a = ap.parse_args()
    try:
        from dotenv import load_dotenv
        load_dotenv(ROOT / ".env")
    except ImportError:
        pass
    out, days = Path(a.out), sr.dates(a.start, a.end)
    if not a.grade_only:
        jobs = [(v, d) for d in days for v in ("C", "D")]
        with ThreadPoolExecutor(a.workers) as ex:
            for msg in ex.map(lambda j: sr.replay(j[0], j[1], out), jobs):
                print(msg, flush=True)
    report = grade_all(out, days)
    (ROOT / "reports" / "m8_golive_2026.md").write_text(report, encoding="utf-8")
    print(report)


if __name__ == "__main__":
    main()
