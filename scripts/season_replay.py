"""Live-season check before a promotion (2026-11-03): replay the morning run of every date in a range under several
flag variants (knowable-then data only: --replay --store local), then grade each variant against the box scores and
against the real morning prop lines we stored.

    python -m scripts.season_replay --start 2026-10-20 --end 2026-11-02 [--variants A,B,C] [--out DIR] [--grade-only]

Variants (every one with NBAPROPS_REPLAY_FIDELITY=on, so the replay mechanics are identical):
  A  live model (main's behaviour)
  B  + M4 tuned k/h + M5 P(play)
  C  + M6 minutes (champion from Storage, trained through 2025-26: no 2026-27 game in training)

Grading
  accuracy  MAE per stat (overnight.grade rules: played, not DQ), all player-games and projected 24+ min, plus the
            confidence groups (low = new / team changers / returns, where minutes were the early-season problem).
  as bets   each (player, game, market) with a sportsbook line fetched at or before the run's as-of (the median of
            the books' latest lines; PrizePicks / Underdog excluded), side = sign(projection - line). "Edge" = the live
            projection-edge rule (|projection - line| >= the per-market threshold in sql/007 v_edge_thresholds),
            graded at -110 against the actual stat; also the public-list filter (strength 1-4x, P(play) >= 0.9, not
            low confidence). Pushes excluded from hit rate.
"""
from __future__ import annotations

import argparse
import datetime as dt
import os
import subprocess
import sys
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

import numpy as np
import pandas as pd

ROOT = Path(__file__).resolve().parents[1]
VARIANTS = {
    "A": {},
    "B": {"NBAPROPS_TUNED_KH": "on", "NBAPROPS_PPLAY": "m5"},
    "C": {"NBAPROPS_TUNED_KH": "on", "NBAPROPS_PPLAY": "m5", "NBAPROPS_MINUTES_MODEL": "lgbm"},
}
THRESH = {"pts": 1.5, "reb": 0.6, "ast": 0.4, "fg3m": 0.3, "pra": 1.9, "pr": 1.7, "pa": 1.6, "ra": 0.8}
MARKETS = list(THRESH)
DFS = {"prizepicks", "underdog"}


def dates(a: dt.date, b: dt.date) -> list[dt.date]:
    return [a + dt.timedelta(days=i) for i in range((b - a).days + 1)]


def replay(variant: str, day: dt.date, out: Path) -> str:
    d = out / variant / str(day)
    if (d / "projections.parquet").exists():
        return f"{variant} {day}: cached"
    d.mkdir(parents=True, exist_ok=True)
    env = {k: v for k, v in os.environ.items() if not k.startswith("NBAPROPS_")}
    env.update(VARIANTS[variant], NBAPROPS_REPLAY_FIDELITY="on", PYTHONIOENCODING="utf-8",
               NBAPROPS_HISTORY_CACHE=str(out / "_history_cache"))
    env.pop("GITHUB_SHA", None)
    r = subprocess.run([sys.executable, "-m", "scripts.daily", "--replay", "--date", str(day), "--mode", "morning",
                        "--store", "local", "--local-dir", str(d)], cwd=ROOT, env=env, capture_output=True, text=True,
                       encoding="utf-8", errors="replace")
    (d / "log.txt").write_text(r.stdout[-20000:] + "\n--- stderr\n" + r.stderr[-20000:], encoding="utf-8")
    if r.returncode != 0 or not (d / "projections.parquet").exists():
        return f"{variant} {day}: FAILED (see {d / 'log.txt'})"
    return f"{variant} {day}: ok"


def load_proj(out: Path, variant: str, days: list[dt.date]) -> pd.DataFrame:
    frames = []
    for day in days:
        p = out / variant / str(day) / "projections.parquet"
        if p.exists():
            f = pd.read_parquet(p)
            frames.append(f[f["mode"] == "morning"])
    return pd.concat(frames, ignore_index=True) if frames else pd.DataFrame()


def actuals(game_ids: list[str]) -> pd.DataFrame:
    from nbaprops import db
    out = []
    for i in range(0, len(game_ids), 40):
        out.append(db.select("player_games", "*", {"game_id": f"in.({','.join(game_ids[i:i + 40])})"}))
    return pd.concat(out, ignore_index=True)


def lines_asof(game_ids: list[str]) -> pd.DataFrame:
    from nbaprops import db
    out = []
    for i in range(0, len(game_ids), 15):
        out.append(db.select("prop_lines", "game_id,book,market,player_key,line,fetched_at",
                             {"game_id": f"in.({','.join(game_ids[i:i + 15])})", "player_key": "not.is.null"}))
    return pd.concat(out, ignore_index=True)


def bets(g: pd.DataFrame, proj: pd.DataFrame, lines: pd.DataFrame) -> pd.DataFrame:
    """One row per (player, game, market) with a line <= as-of: projection, consensus line, side, result."""
    asof = proj[["game_id", "player_key", "asof_utc"]].drop_duplicates(["game_id", "player_key"])
    ln = lines[~lines["book"].isin(DFS)].merge(asof, on=["game_id", "player_key"])
    ln = ln[pd.to_datetime(ln["fetched_at"], utc=True) <= pd.to_datetime(ln["asof_utc"], utc=True)]
    ln = ln.sort_values("fetched_at").drop_duplicates(["game_id", "player_key", "market", "book"], keep="last")
    cons = ln.groupby(["game_id", "player_key", "market"], as_index=False)["line"].median()
    rows = []
    gi = g.set_index(["game_id", "player_key"])
    pi = proj.drop_duplicates(["game_id", "player_key"]).set_index(["game_id", "player_key"])
    for r in cons.itertuples(index=False):
        k = (r.game_id, r.player_key)
        if k not in gi.index or k not in pi.index:
            continue
        a = gi.loc[k]
        if not bool(a["played"]) or bool(a["dq_excluded"]):
            continue
        p = pi.loc[k]
        projv, act = float(p[f"proj_{r.market}"]), float(a[f"act_{r.market}"])
        gap = projv - float(r.line)
        if gap == 0:
            continue
        side = "over" if gap > 0 else "under"
        res = "push" if act == r.line else ("win" if (act > r.line) == (side == "over") else "loss")
        rows.append({"game_id": r.game_id, "player_key": r.player_key, "market": r.market, "line": float(r.line),
                     "projection": projv, "side": side, "ratio": abs(gap) / THRESH[r.market], "result": res,
                     "p_play": float(p["p_play"]), "confidence": p["confidence"]})
    return pd.DataFrame(rows)


def record(b: pd.DataFrame) -> str:
    w, l = int((b["result"] == "win").sum()), int((b["result"] == "loss").sum())
    if not w + l:
        return "-"
    units = w * (100 / 110) - l
    return f"{w}-{l} ({w / (w + l) * 100:.1f}%, {units:+.1f}u)"


def grade_all(out: Path, days: list[dt.date], variants: list[str]) -> str:
    from nbaprops.pipeline.overnight import GRADE_STATS, grade
    projs = {v: load_proj(out, v, days) for v in variants}
    gids = sorted(set().union(*[set(p["game_id"].astype(str)) for p in projs.values() if len(p)]))
    pg, lines = actuals(gids), lines_asof(gids)
    now = dt.datetime.now(dt.timezone.utc)
    stats = ["min", "pts", "reb", "ast", "fg3m", "pra", "stl", "blk", "tov"]
    stats = [s for s in stats if s in GRADE_STATS or s in ("pra",)]
    md = [f"# Live-season replay {days[0]} to {days[-1]} (morning runs)\n",
          "Replays use only knowable-then data. A = live model, B = + M4 tuned k/h + M5 P(play), C = B + M6 minutes.\n"]
    graded, bet = {}, {}
    for v, p in projs.items():
        if not len(p):
            continue
        g = grade(p, pg, now)
        graded[v] = (g, p)
        bet[v] = bets(g, p, lines)
    # common player-games only (every variant projected them), so the comparison is like for like
    keys = None
    for v, (g, _) in graded.items():
        k = set(map(tuple, g[g["played"] & ~g["dq_excluded"]][["game_id", "player_key"]].values))
        keys = k if keys is None else keys & k
    md.append(f"Common graded player-games: {len(keys):,}\n")
    for v in bet:                                    # bets on the same player-games for every variant too
        if len(bet[v]):
            bet[v] = bet[v][[(g_, p_) in keys for g_, p_ in bet[v][["game_id", "player_key"]].values]]

    def mae_table(sel_name, mask_fn):
        hdr = "| stat | " + " | ".join(variants) + " | best |\n|---|" + "---|" * (len(variants) + 1)
        rows = []
        for s in ["min", "pts", "reb", "ast", "fg3m", "pra", "pr", "pa", "ra", "stl", "blk", "tov"]:
            vals = {}
            for v, (g, p) in graded.items():
                if f"err_{s}" not in g:
                    continue
                gg = g[[tuple(x) in keys for x in g[["game_id", "player_key"]].values]]
                gg = gg[mask_fn(gg, p)]
                vals[v] = gg[f"err_{s}"].abs().mean()
            if not vals:
                continue
            best = min(vals, key=vals.get)
            base = vals.get("A")
            cells = [f"{vals[v]:.3f}" + (f" ({(vals[v] / base - 1) * 100:+.1f}%)" if base and v != "A" else "")
                     for v in variants if v in vals]
            rows.append(f"| {s.upper()} | " + " | ".join(cells) + f" | {best} |")
        n = None
        for v, (g, p) in graded.items():
            gg = g[[tuple(x) in keys for x in g[["game_id", "player_key"]].values]]
            n = int(mask_fn(gg, p).sum())
        return f"\n## MAE: {sel_name} ({n:,} player-games)\n\n" + hdr + "\n" + "\n".join(rows) + "\n"

    pa = {v: graded[v][1].drop_duplicates(["game_id", "player_key"]).set_index(["game_id", "player_key"]) for v in graded}
    base_proj = pa.get("A", next(iter(pa.values())))

    def sel_minutes(gg, p):          # projected 24+ min by the live model, so the group is the same for every variant
        idx = pd.MultiIndex.from_frame(gg[["game_id", "player_key"]])
        return pd.Series(base_proj.reindex(idx)["proj_min"].values >= 24, index=gg.index)

    def sel_conf(level):
        def f(gg, p):
            idx = pd.MultiIndex.from_frame(gg[["game_id", "player_key"]])
            return pd.Series(base_proj.reindex(idx)["confidence"].values == level, index=gg.index)
        return f

    md.append(mae_table("all", lambda gg, p: pd.Series(True, index=gg.index)))
    md.append(mae_table("projected 24+ min (live model)", sel_minutes))
    md.append(mae_table("low confidence (new players, team changers, returns)", sel_conf("low")))
    md.append(mae_table("medium confidence (few games this season)", sel_conf("medium")))

    md.append("\n## As bets vs the stored morning lines (consensus of sportsbooks, graded at -110)\n\n"
              "| variant | every prop (side only) | edges (live threshold) | public-list filter (1-4x, P(play) >= 0.9, not low) | edges, top 10 per day |\n|---|---|---|---|---|\n")
    for v, b in bet.items():
        if not len(b):
            continue
        e = b[b["ratio"] >= 1]
        pub = e[(e["ratio"] <= 4) & (e["p_play"] >= 0.9) & (e["confidence"] != "low")]
        b2 = pub.merge(graded[v][1][["game_id", "game_date"]].drop_duplicates(), on="game_id")
        top = b2.sort_values("ratio", ascending=False).drop_duplicates(["game_date", "player_key"]).groupby("game_date").head(10)
        md.append(f"| {v} | {record(b)} | {record(e)} | {record(pub)} | {record(top)} |\n")
    md.append("\nPer market, edges (live threshold):\n\n| market | " + " | ".join(bet) + " |\n|---|" + "---|" * len(bet) + "\n")
    for m in MARKETS:
        md.append(f"| {m.upper()} | " + " | ".join(record(b[(b['market'] == m) & (b['ratio'] >= 1)]) for b in bet.values()) + " |\n")
    return "".join(md)


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--start", type=dt.date.fromisoformat, required=True)
    ap.add_argument("--end", type=dt.date.fromisoformat, required=True)
    ap.add_argument("--variants", default="A,B,C")
    ap.add_argument("--out", default=str(ROOT / "data" / "season_replay"))
    ap.add_argument("--grade-only", action="store_true")
    ap.add_argument("--workers", type=int, default=3)
    a = ap.parse_args()
    try:
        from dotenv import load_dotenv
        load_dotenv(ROOT / ".env")
    except ImportError:
        pass
    out, days, variants = Path(a.out), dates(a.start, a.end), a.variants.split(",")
    if not a.grade_only:
        jobs = [(v, d) for d in days for v in variants]
        with ThreadPoolExecutor(a.workers) as ex:
            for msg in ex.map(lambda j: replay(j[0], j[1], out), jobs):
                print(msg, flush=True)
    report = grade_all(out, days, variants)
    (ROOT / "reports").mkdir(exist_ok=True)
    (ROOT / "reports" / "season_replay_2026.md").write_text(report, encoding="utf-8")
    print(report)


if __name__ == "__main__":
    main()
