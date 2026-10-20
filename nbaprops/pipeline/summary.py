"""Readable Markdown for the GitHub Actions run summary page (until the Lovable dashboard exists)."""
from __future__ import annotations

import pandas as pd

from nbaprops import flags
from nbaprops.pipeline.inputs import ET

SHOW = [("proj_min", "MIN"), ("proj_pts", "PTS"), ("proj_reb", "REB"), ("proj_ast", "AST"), ("proj_fg3m", "3PM"),
        ("proj_pra", "PRA")]
CONF = {"low": "low", "medium": "med", "normal": ""}


def _time(ts) -> str:
    t = pd.Timestamp(ts).tz_convert(ET)
    return f"{t.hour % 12 or 12}:{t.minute:02d} {'PM' if t.hour >= 12 else 'AM'} ET"


def _line(spread_home, total, home) -> str:
    if pd.isna(spread_home):
        return "no line"
    s = "PK" if spread_home == 0 else f"{home} {spread_home:+.1f}"
    return f"{s} · O/U {total:g}"


def slate_md(run: dict, proj: pd.DataFrame, games: list[dict], info: dict, min_minutes: float = 10.0) -> str:
    """Per-game tables; shows players with expected minutes (P(play) × projected minutes) >= min_minutes."""
    kind = " · **REPLAY**" if run["run_kind"] == "replay" else ""
    out = [f"## NBA projections · {run['target_date']} · {run['mode']}{kind}", "",
           f"Run `{run['run_id']}` · as-of {_time(run['asof_utc'])} · model `{run['model_version']}`", "",
           "| source | status |", "|---|---|"]
    for k, v in info.items():
        out.append(f"| {k} | {v} |")
    if not len(proj):
        return "\n".join(out + ["", "_No games to project._"]) + "\n"
    out += ["", f"Projections are conditional on playing. P(play): injury report status ({'M5 model' if flags.PPLAY == 'm5' else 'placeholder table'}) when "
            f"listed, else share of his last 10 active games he appeared in. Shown: expected minutes "
            f"(P(play) × MIN) ≥ {min_minutes:g}. "
            "Confidence: low = rookie/no history, team-changer first 5 games, or back from 10+ game absence; "
            "med = first 5 games of the season (carryover) or team-changer games 6-15."]
    for g in sorted(games, key=lambda g: g["tip_utc"]):
        p = proj[proj["game_id"] == g["espn_game_id"]]
        if not len(p):
            continue
        r0 = p.iloc[0]
        out += ["", f"### {g['away']} @ {g['home']} · {_time(g['tip_utc'])} · {_line(r0['spread_home'], r0['total'], g['home'])}"]
        for team in (g["away"], g["home"]):
            t = p[p["team"] == team].sort_values("proj_min", ascending=False)
            exp = t["p_play"] * t["proj_min"]
            show = t[(t["p_play"] > 0) & (exp >= min_minutes)]
            out += ["", f"**{team}** · expected team minutes (all roster, P(play) × MIN): {exp.sum():.0f}", "",
                    "| player | status | P(play) | conf | " + " | ".join(l for _, l in SHOW) + " |",
                    "|---|---|---|---|" + "---|" * len(SHOW)]
            for r in show.itertuples(index=False):
                st = r.injury_status or ""
                out.append(f"| {r.player_name} | {st} | {r.p_play:.2f} | {CONF.get(r.confidence, '')} | "
                           + " | ".join(f"{getattr(r, c):.1f}" for c, _ in SHOW) + " |")
            out_list = t[t["p_play"] == 0]["player_name"].tolist()
            if out_list:
                out.append(f"\nOut: {', '.join(out_list)}")
            hidden = len(t) - len(show) - len(out_list)
            if hidden > 0:
                out.append(f"\n_{hidden} more roster players under {min_minutes:g} expected min (stored, not shown)._")
    lc = proj.drop_duplicates("player_key")["confidence"].value_counts()
    out += ["", f"Players projected: {proj['player_key'].nunique()} · confidence low {lc.get('low', 0)}, "
            f"medium {lc.get('medium', 0)}, normal {lc.get('normal', 0)}"]
    return "\n".join(out) + "\n"


def overnight_md(run: dict, info: dict, grades: pd.DataFrame, dq: pd.DataFrame) -> str:
    kind = " · **REPLAY**" if run["run_kind"] == "replay" else ""
    out = [f"## NBA overnight · ingest + grade · {run['target_date']}{kind}", "",
           f"Run `{run['run_id']}`", "", "| step | result |", "|---|---|"]
    for k, v in info.items():
        out.append(f"| {k} | {v} |")
    if len(dq):
        out += ["", "**Data quality issues**", "", "| game | team | check | status | detail |", "|---|---|---|---|---|"]
        for r in dq.itertuples(index=False):
            out.append(f"| {r.espn_game_id} | {r.team or ''} | {r.check} | {r.status} | {str(r.detail)[:80]} |")
    g = grades[grades["played"] & ~grades["dq_excluded"]] if len(grades) else grades
    if len(g):
        out += ["", "**Grading** (MAE, played ≥ 1 min, projections conditional on playing)", "",
                "| version | n | MIN | PTS | REB | AST | 3PM | STL | BLK | TOV | PRA |", "|---|---|" + "---|" * 9]
        for mode, d in g.groupby("mode"):
            out.append(f"| {mode} | {len(d)} | " + " | ".join(
                f"{d[f'err_{s}'].abs().mean():.2f}" for s in ("min", "pts", "reb", "ast", "fg3m", "stl", "blk", "tov", "pra")) + " |")
        last = g.sort_values("run_id").drop_duplicates(["game_id", "player_key"], keep="last")
        out += ["", "| latest version by confidence | n | MIN | PTS | REB | AST | PRA |", "|---|---|---|---|---|---|---|"]
        for c, d in last.groupby("confidence"):
            out.append(f"| {c} | {len(d)} | " + " | ".join(f"{d[f'err_{s}'].abs().mean():.2f}" for s in
                                                           ("min", "pts", "reb", "ast", "pra")) + " |")
        dnp = grades[~grades["played"]].drop_duplicates(["game_id", "player_key"])
        out.append(f"\nProjected players who did not play (≥ 1 min): {len(dnp)} "
                   f"(mean P(play) given to them: {dnp['p_play'].mean():.2f})" if len(dnp) else "")
    else:
        out += ["", "_No projections to grade for these games._"]
    return "\n".join(out) + "\n"
