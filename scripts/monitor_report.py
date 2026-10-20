"""Milestone 9 watch list from the nightly tables (monitor_daily, model_alerts, challenger_status).

    python -m scripts.monitor_report [--days 14] [--mode pretip] [--local-dir DIR]

Rolling window per stat for the champion version family: n, bias, MAE, 50% / 80% coverage, CRPS, distribution
mean bias; PTS >= 20 (and the other lines) reliability by decile; P(play) calibration by status and run time; open
alerts; the latest challenger decision.
"""
from __future__ import annotations

import argparse
import datetime as dt
from pathlib import Path

import pandas as pd

from nbaprops.pipeline.store import LocalStore, SupabaseStore


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--days", type=int, default=14)
    ap.add_argument("--mode", default="pretip")
    ap.add_argument("--local-dir")
    args = ap.parse_args()
    store = LocalStore(Path(args.local_dir)) if args.local_dir else SupabaseStore()
    since = (dt.date.today() - dt.timedelta(days=args.days - 1)).isoformat() if not args.local_dir else "2000-01-01"
    md = store.read("monitor_daily", "*", {"game_date": f"gte.{since}"})
    if not len(md):
        print("No monitor rows yet (needs NBAPROPS_MONITOR=on and sql/009).")
        return
    md = md[~md["model_version"].str.contains(r"\+m7-rates-", regex=True)]
    ver = md["model_version"].str.split("@").str[0].value_counts().index[0]
    md = md[md["model_version"].str.startswith(ver)]
    out = [f"## Watch list, {md['game_date'].min()} to {md['game_date'].max()} ({args.mode}, {ver})", "",
           "| stat | n | bias | MAE | 50% cov | 80% cov | CRPS | dist mean bias |", "|---|---|---|---|---|---|---|---|"]
    pt = md[(md["metric"] == "point") & (md["segment"] == "all") & (md["mode"] == args.mode)].groupby("stat")[["n", "sum_err", "sum_abs"]].sum()
    ds = md[(md["metric"] == "dist") & (md["segment"] == "all") & (md["mode"] == args.mode)].groupby("stat")[["n", "hit50", "hit80", "sum_crps", "sum_err"]].sum()
    for s in ["min", "pts", "reb", "ast", "fg3m", "stl", "blk", "tov", "pra", "pr", "pa", "ra"]:
        p = pt.loc[s] if s in pt.index else None
        d = ds.loc[s] if s in ds.index else None
        cells = [f"{int(p['n']):,}" if p is not None else "-",
                 f"{p['sum_err'] / p['n']:+.2f}" if p is not None else "-", f"{p['sum_abs'] / p['n']:.2f}" if p is not None else "-"]
        cells += ([f"{d['hit50'] / d['n']:.1%}", f"{d['hit80'] / d['n']:.1%}", f"{d['sum_crps'] / d['n']:.3f}",
                   f"{d['sum_err'] / d['n']:+.2f}"] if d is not None else ["-"] * 4)
        out.append(f"| {s.upper()} | " + " | ".join(cells) + " |")
    pr = md[(md["metric"] == "prob") & (md["mode"] == args.mode)]
    for seg, g in pr.groupby("segment"):
        b = g.groupby("level")[["n", "sum_p", "sum_y"]].sum()
        out += ["", f"**P({seg}) reliability**: " + ", ".join(
            f"{r.sum_p / r.n:.2f}->{r.sum_y / r.n:.2f} (n {int(r.n)})" for r in b.itertuples() if r.n)]
    pp = md[md["metric"] == "pplay"].groupby(["mode", "level"])[["n", "sum_p", "sum_y", "sum_brier"]].sum()
    out += ["", "| run | status | n | mean P(play) | played | Brier |", "|---|---|---|---|---|---|"]
    out += [f"| {m} | {s} | {int(r.n):,} | {r.sum_p / r.n:.3f} | {r.sum_y / r.n:.3f} | {r.sum_brier / r.n:.4f} |"
            for (m, s), r in pp.iterrows()]
    al = store.read("model_alerts", "*", {"status": "eq.open"})
    out += ["", f"**Open alerts: {len(al)}**"] + [f"- {r.severity}: {r.message}" + (f" -> {r.action}" if r.action else "")
                                                 for r in al.itertuples()] if len(al) else ["", "**Open alerts: 0**"]
    ch = store.read("challenger_status", "*")
    if len(ch):
        r = ch.sort_values("asof_date").iloc[-1]
        out += ["", f"Challenger {r['challenger']} ({r['asof_date']}): {r['days']} days, {int(r['n']):,} player-games, "
                    f"overall {r['overall']:.4f}, p {r['p_value']:.3f} -> **{r['decision']}**"]
    print("\n".join(out))


if __name__ == "__main__":
    main()
