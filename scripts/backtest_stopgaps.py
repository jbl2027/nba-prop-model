"""Opening-night stopgaps backtest: appearance-share P(play) and team minutes scaled to 240.

    python -m scripts.backtest_stopgaps

Populations per team-game (DQ-flagged team-games excluded):
  active  everyone ESPN listed in the box (played or DNP); inactive players are not listed. Like a
          perfect injury report (inactives known to be out).
  roster  active + players listed for the team earlier AND later that season but not in this game
          (injured / inactive / G League), as unlisted roster players with P(play) from the stopgap.
          Like no injury report at all. The live pipeline sits between the two.
P(play) methods: 1.0 (current); appearance share over the team's last 10 games (unlisted = miss); appearance
share over his last 10 active (box-listed) games (chosen: see nbaprops/availability.py). Scored with Brier and expected-value MAE
(P(play) × conditional projection vs actual, 0 if no appearance). Scaling scored on conditional MAE
of players who played (min ≥ 1). Prior for no-slot players fitted on 2022-23 (tuning). The decision
season is 2025-26; 2022-23 (tuning) and 2023-24 / 2024-25 shown for reference.
Writes reports/m3_stopgaps.md and reference/structural_params.json["appearance_prior"].
"""
from __future__ import annotations

import json

import numpy as np
import pandas as pd

from nbaprops import availability as av
from nbaprops import structural as st
from scripts.run_baseline import LABEL, OUT, PARAMS, ROOT, load

SEASONS = ["2022-23", "2023-24", "2024-25", "2025-26"]
PRIOR_SEASONS = ["2022-23"]
SHOW = ["min", "pts", "reb", "ast", "fg3m", "stl", "blk", "tov", "pra"]


def inactive_rows(pg: pd.DataFrame, games: pd.DataFrame) -> pd.DataFrame:
    """Rows for players on a team's roster (listed before and after, same season) but not listed in a game."""
    g = games[games["season_type"].isin(st.HISTORY_TYPES)][["game_id", "season", "tip_utc", "home", "away"]]
    tg = pd.concat([g.rename(columns={"home": "team"}).drop(columns="away"),
                    g.rename(columns={"away": "team"}).drop(columns="home")])
    l = pg.merge(g[["game_id", "season", "tip_utc"]], on="game_id")
    l["pid"] = st.player_key(l["nba_player_id"], l["espn_player_id"])
    span = l.groupby(["pid", "season", "team"]).agg(a=("tip_utc", "min"), b=("tip_utc", "max"),
                                                     nba_player_id=("nba_player_id", "first"),
                                                     espn_player_id=("espn_player_id", "first"),
                                                     player_name=("player_name", "first")).reset_index()
    x = span.merge(tg, on=["season", "team"])
    x = x[(x["tip_utc"] > x["a"]) & (x["tip_utc"] < x["b"])]
    x = x.merge(l[["pid", "game_id"]].assign(_l=True), on=["pid", "game_id"], how="left")
    x = x[x["_l"].isna()]
    return x[["game_id", "espn_player_id", "nba_player_id", "player_name", "team"]].assign(
        did_not_play=True, dq_flag=False, is_target=True)


def frame() -> tuple[pd.DataFrame, dict]:
    params = json.loads(PARAMS.read_text())
    games, pg = load("games"), load("player_games")
    extra = inactive_rows(pg, games)
    df = st.prepare(pd.concat([pg.assign(is_target=False), extra], ignore_index=True), games,
                    pd.read_parquet(OUT / "players.parquet"))
    df["population"] = np.where(df["is_target"], "inactive", "active")
    proj = st.project(df, params["padding_minutes"], params["rookie_minutes"])
    flat = {b: 0.5 for b in st.DRAFT_BUCKETS}
    shares, priors = {}, {}
    for den in ("team", "listed"):
        rows = None if den == "team" else ~df["is_target"].to_numpy()        # listed prior: active rows only
        sh = av.appearance_share(df, games, flat, denominator=den)
        priors[den] = av.fit_share_prior(sh if rows is None else sh[rows], df, PRIOR_SEASONS)
        shares[den] = av.appearance_share(df, games, priors[den], denominator=den)["app_share"].rename(f"app_{den}")
    share = pd.concat(shares.values(), axis=1)
    prior = priors["listed"]
    actual = st.add_combos(df[st.STATS[:1] + list(st.COUNTS) + ["fg2m", "fg3m", "ftm", "pts"]].copy())
    d = proj.join(share).join(actual[st.STATS].add_prefix("act_"))
    d["appeared"] = df["played"] & (df["min"] >= 1)
    for s in st.STATS:
        d[f"act_{s}"] = d[f"act_{s}"].where(d["appeared"], 0.0)
    dq = df.groupby(["game_id", "team"])["dq_flag"].transform(lambda x: x.fillna(False).astype(bool).any())
    d = d[~dq.values & d["proj_min"].notna()]
    d["population"] = df.loc[d.index, "population"]
    d["team_game_no"] = df.loc[d.index, "team_game_no"]
    d["min_high"] = av.minutes_high(df).loc[d.index]
    return d, priors


def ev_mae(d: pd.DataFrame, p: pd.Series, s: str) -> float:
    return float((p * d[f"proj_{s}"] - d[f"act_{s}"]).abs().mean())


def cond_mae(d: pd.DataFrame, s: str) -> float:
    a = d[d["appeared"]]
    return float((a[f"proj_{s}"] - a[f"act_{s}"]).abs().mean())


def fmt_row(name: str, n: int, vals: dict, best: dict) -> str:
    return f"| {name} | {n:,} | " + " | ".join(
        (f"**{v:.3f}**" if np.isclose(v, best[k]) else f"{v:.3f}") for k, v in vals.items()) + " |"


def pplay_table(d: pd.DataFrame, title: str) -> list[str]:
    cols = ["Brier"] + [f"EV {LABEL[s]}" for s in ("min", "pts", "reb", "ast", "pra")]
    rows = []
    for name, p in (("P(play) = 1.0 (current)", pd.Series(1.0, index=d.index)),
                    ("share of team's last 10 games", d["app_team"]),
                    ("share of his last 10 active games (chosen)", d["app_listed"])):
        v = {"Brier": float(((p - d["appeared"]) ** 2).mean())}
        v.update({f"EV {LABEL[s]}": ev_mae(d, p, s) for s in ("min", "pts", "reb", "ast", "pra")})
        rows.append((name, len(d), v))
    best = {k: min(r[2][k] for r in rows) for k in cols}
    return ["", f"**{title}** (appearance rate {d['appeared'].mean():.3f})", "",
            "| P(play) | n | " + " | ".join(cols) + " |", "|---|---|" + "---|" * len(cols)] + \
        [fmt_row(*r, best) for r in rows]


def scaled(d: pd.DataFrame, pcol: str, pop: str) -> pd.DataFrame:
    x = d if pop == "roster" else d[d["population"] == "active"]
    x = x.assign(p_play=pcol if isinstance(pcol, float) else x[pcol])
    return av.scale_team_minutes(x)


def scale_table(d: pd.DataFrame, title: str) -> tuple[list[str], dict]:
    act = d[d["population"] == "active"]
    variants = [("no scaling (current)", act, act)]
    for name, pcol, pop in (("scaled, P(play)=1.0, active", 1.0, "active"),
                            ("scaled, active-games share, active", "app_listed", "active"),
                            ("scaled, active-games share, roster", "app_listed", "roster"),
                            ("scaled, team-games share, roster", "app_team", "roster")):
        x = scaled(d, pcol, pop)
        variants.append((name, x, x[x["population"] == "active"]))
    for pop in ("active", "roster"):                   # 28+ fixed, others scaled (user, 2026-10-18)
        x = d if pop == "roster" else act
        x = av.scale_bench(x.assign(p_play=x["app_listed"]))
        variants.append((f"28+ fixed, others to 240 (cap: high), {pop}", x, x[x["population"] == "active"]))
    x = av.scale_bench(act.assign(p_play=act["app_listed"]), up=False)
    variants.append(("28+ fixed, others scaled DOWN only, active", x, x))
    rows, rows24, info = [], [], {}
    big = act.loc[act["appeared"] & (act["proj_min"] >= 24), "proj_min"].index    # unscaled proj 24+
    for name, full, a in variants:
        rows.append((name, int(a["appeared"].sum()), {LABEL[s]: cond_mae(a, s) for s in SHOW}))
        a24 = a.loc[a.index.intersection(big)]
        rows24.append((name, len(a24), {LABEL[s]: cond_mae(a24, s) for s in SHOW}))
        if "min_scale" in full and not name.startswith("28+"):
            sc = full.groupby(["game_id", "team"])["min_scale"].max()
            info[name] = sc.quantile([0.1, 0.5, 0.9]).round(3).tolist()
    out = []
    for t, rr in ((f"{title}, all who played", rows), (f"{title}, projected 24+ min (unscaled)", rows24)):
        best = {LABEL[s]: min(r[2][LABEL[s]] for r in rr) for s in SHOW}
        out += ["", f"**{t}** (conditional MAE)", "", "| projection | n | " + " | ".join(LABEL[s] for s in SHOW) + " |",
                "|---|---|" + "---|" * len(SHOW)] + [fmt_row(*r, best) for r in rr]
    return out, info


def main() -> None:
    d, priors = frame()
    prior = priors["listed"]
    params = json.loads(PARAMS.read_text())
    params["appearance_prior"], params["appearance_prior_seasons"] = prior, PRIOR_SEASONS
    PARAMS.write_text(json.dumps(params, indent=2))
    md = ["# Opening-night stopgaps: appearance-share P(play) and 240-minute team scaling", "",
          "Active = players listed in the box (like a perfect injury report); roster = active + players listed "
          "for the team before and after that game but not in it (like no injury report). Brier = mean "
          "(P(play) − appeared)². EV = MAE of P(play) × conditional projection vs actual (0 when he did not "
          "appear). Conditional MAE = players who played ≥ 1 min. Bold = best. DQ-flagged team-games excluded.",
          "", f"No-history prior, active games (fitted on {', '.join(PRIOR_SEASONS)}): "
          + ", ".join(f"{k} {v:.2f}" for k, v in prior.items()),
          "", "**Decision:** P(play) for players not on the report = share of his last 10 active games "
          "(82-game carryover). On active players (= not on the report, which is who it applies to live) it beats "
          "P(play) = 1.0 and the team-games share on Brier and EV MAE in every season, incl. the first 5 games. "
          "Only if the report missed injured players (roster population) would the team-games share be better. "
          "Team minutes scaling to 240 is NOT used: it makes minutes MAE worse in every season and setup, "
          "also in the teams' first 5 games. "
          "28+ min fixed, others scaled to 240 (up capped at the rolling 82-game high): worse minutes on 2025-26 "
          "and in the first 5 games (scaling UP is what hurts) - not used. Down-only (teams over 240): better PTS/"
          "REB/AST/3PM/PRA in every season and in the first 5 games, minutes +0.03 worse in-season: off "
          "(projector.BENCH_SCALE_DOWN) pending the user's call."]
    scale_info = {}
    for s in SEASONS:
        x = d[d["season"] == s]
        tag = "tuning" if s in PRIOR_SEASONS else "test" + (" · decision season" if s == "2025-26" else "")
        md += ["", f"## {s} ({tag})", "", "### 1. P(play) for players not on the report"]
        for pop in ("active", "roster"):
            y = x if pop == "roster" else x[x["population"] == "active"]
            md += pplay_table(y, f"{pop}, all games")
            md += pplay_table(y[y["team_game_no"] < 5], f"{pop}, team's first 5 games (carryover)")
        md += ["", "### 2. Team minutes scaled to 240"]
        t, info = scale_table(x, s)
        md += t
        t5, _ = scale_table(x[x["team_game_no"] < 5], f"{s}, team's first 5 games")
        md += t5
        scale_info[s] = info
        md += ["", "Team scale factor (10th / 50th / 90th pct): " +
               "; ".join(f"{k}: {v[0]} / {v[1]} / {v[2]}" for k, v in info.items())]
    (ROOT / "reports" / "m3_stopgaps.md").write_text("\n".join(md) + "\n", encoding="utf-8")
    print("\n".join(md))


if __name__ == "__main__":
    main()
