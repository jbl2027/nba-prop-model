"""Minutes challengers: season-start carryover weight / role reset (structural) and bench scale-down membership.

    python -m scripts.backtest_minutes_role        -> reports/m3_minutes_role.md

Why: early-season role changes (e.g. Ty Jerome 2026-27: 32 min in 3 straight starts, projected 22.6) lag because the
carried-over average still counts like ~3.4 games, and BENCH_SCALE_DOWN then squeezes players just under 28 min when a
team's Σ P(play)·minutes is inflated by fringe players.

Live baseline = structural minutes + BENCH_SCALE_DOWN (28+ fixed, others scaled down, teams over 240), P(play) for players
not on the report = active-games appearance share. Population: box-listed (active) players, DQ team-games excluded.
Scored on conditional MAE (played >= 1 min): all games and the team's first 15 games (where the carryover matters).
Variants are chosen on 2022-23 (tuning); 2023-24, 2024-25, 2025-26 are one-shot tests, each reported separately.
Promotion check (spec 8.4 adapted to MAE, no distributions yet): game-clustered bootstrap p < 0.05 on PRA and MIN over
the three test seasons together, and no stat worse by > 1% in any test season. Live code is unchanged (defaults = None).
"""
from __future__ import annotations

import numpy as np
import pandas as pd

from nbaprops import availability as av
from nbaprops import structural as st
from scripts.backtest_stopgaps import frame
from scripts.run_baseline import LABEL, ROOT

TUNE, TESTS = "2022-23", ["2023-24", "2024-25", "2025-26"]
SHOW = ["min", "pts", "reb", "ast", "fg3m", "pra"]
STRUCT = {"current": (None, None), "carry weight 2": (2.0, None), "carry weight 1": (1.0, None),
          "role reset 6 min": (None, 6.0), "role reset 4 min": (None, 4.0)}
SCALE = {"current (28+ fixed)": {}, "24+ fixed": {"fixed_min": 24.0}, "fringe P(play)<0.6 not counted": {"min_p_play": 0.6},
         "factor floor 0.85": {"min_factor": 0.85}}
EARLY = 15


def project_variant(weight, reset) -> pd.DataFrame:
    st.MIN_CARRY_WEIGHT, st.MIN_ROLE_RESET = weight, reset
    try:
        d, _ = frame()
    finally:
        st.MIN_CARRY_WEIGHT = st.MIN_ROLE_RESET = None
    return d[d["population"] == "active"]


def live(d: pd.DataFrame, **kw) -> pd.DataFrame:
    return av.scale_bench(d.assign(p_play=d["app_listed"]), up=False, **kw)


def mae(a: pd.DataFrame, s: str) -> float:
    a = a[a["appeared"]]
    return float((a[f"proj_{s}"] - a[f"act_{s}"]).abs().mean())


def score(x: pd.DataFrame) -> dict:
    return {s: mae(x, s) for s in SHOW}


def rel(v: dict, base: dict) -> float:
    return float(np.mean([v[s] / base[s] - 1 for s in SHOW]))


def bootstrap_p(cur: pd.DataFrame, new: pd.DataFrame, s: str, n: int = 2000, seed: int = 7) -> float:
    """Share of game-clustered resamples in which the challenger is NOT better (one-sided p)."""
    a = cur[cur["appeared"]].index
    e = pd.DataFrame({"g": cur.loc[a, "game_id"], "c": (cur.loc[a, f"proj_{s}"] - cur.loc[a, f"act_{s}"]).abs(),
                      "n": (new.loc[a, f"proj_{s}"] - new.loc[a, f"act_{s}"]).abs()}).groupby("g")[["c", "n"]].sum()
    rng = np.random.default_rng(seed)
    idx = rng.integers(0, len(e), size=(n, len(e)))
    diff = e["n"].to_numpy()[idx].sum(1) - e["c"].to_numpy()[idx].sum(1)
    return float((diff >= 0).mean())


def table(rows: list[tuple[str, int, dict]], base: dict) -> list[str]:
    best = {s: min(r[2][s] for r in rows) for s in SHOW}
    out = ["| variant | n | " + " | ".join(LABEL[s] for s in SHOW) + " | avg Δ vs current |",
           "|---|---|" + "---|" * (len(SHOW) + 1)]
    for name, n, v in rows:
        cells = [(f"**{v[s]:.3f}**" if np.isclose(v[s], best[s]) else f"{v[s]:.3f}") for s in SHOW]
        out.append(f"| {name} | {n:,} | " + " | ".join(cells) + f" | {rel(v, base) * 100:+.2f}% |")
    return out


def main() -> None:
    proj = {name: project_variant(*cfg) for name, cfg in STRUCT.items()}
    cands = {f"minutes: {k}": live(v) for k, v in proj.items()}
    cands.update({f"scale: {k}": live(proj["current"], **kw) for k, kw in SCALE.items() if kw})
    cur = cands["minutes: current"]

    def season_rows(x_of, s, early=False):
        rows = []
        for name, d in cands.items():
            x = d[d["season"] == s]
            if early:
                x = x[x["team_game_no"] < EARLY]
            rows.append((name, int(x["appeared"].sum()), score(x)))
        return rows

    tune_all = season_rows(None, TUNE)
    base = dict(tune_all[0][2])
    tune_early = season_rows(None, TUNE, early=True)
    base_e = dict(tune_early[0][2])
    # pick the best structural and the best scale variant on the tuning season (all games + first 15, equal weight)
    score_t = {n: rel(v, base) + rel(ve, base_e) for (n, _, v), (_, _, ve) in zip(tune_all, tune_early)}
    best_m = min((n for n in score_t if n.startswith("minutes:")), key=score_t.get)
    best_s = min((n for n in score_t if n.startswith("scale:")), key=lambda n: min(score_t[n], 0.0))
    if score_t[best_s] >= 0:
        best_s = "scale: current (28+ fixed)"
    combo = f"{best_m.split(': ', 1)[1]} + {best_s.split(': ', 1)[1]}"
    w, r = STRUCT[best_m.split(": ", 1)[1]]
    kw = SCALE.get(best_s.split(": ", 1)[1], {})
    cands[f"combo: {combo}"] = live(proj[best_m.split(": ", 1)[1]], **kw)
    chosen = f"combo: {combo}"

    md = ["# Minutes challengers: season-start carryover, role reset, bench scale-down", "",
          __doc__.split("\n\n", 2)[1].replace("\n", " "), "", __doc__.split("\n\n", 2)[2].strip().replace("\n", " "), "",
          f"Chosen on {TUNE}: **{chosen.split(': ', 1)[1]}** (best structural variant + best scale variant, "
          "average relative MAE change over MIN/PTS/REB/AST/3PM/PRA, all games and first 15 games equally weighted).", ""]
    verdict = {}
    for s in [TUNE] + TESTS:
        tag = "tuning" if s == TUNE else "one-shot test"
        for early in (False, True):
            rows = season_rows(None, s, early)
            md += [f"## {s} ({tag}), {'team first 15 games' if early else 'all games'} (conditional MAE)", ""]
            md += table(rows, rows[0][2]) + [""]
            if s in TESTS:
                v = dict((n, x) for n, _, x in rows)
                verdict.setdefault(s, {})["early" if early else "all"] = {
                    st_: v[chosen][st_] / v["minutes: current"][st_] - 1 for st_ in SHOW}
    test_cur = cur[cur["season"].isin(TESTS)]
    test_new = cands[chosen][cands[chosen]["season"].isin(TESTS)]
    ps = {s: bootstrap_p(test_cur, test_new, s) for s in ("min", "pra")}
    worst = max(max(v["all"].values()) for v in verdict.values())
    ok = all(p < 0.05 for p in ps.values()) and worst <= 0.01
    md += ["## Promotion check (test seasons)", "",
           f"Game-clustered bootstrap p (challenger not better), 3 test seasons together: MIN {ps['min']:.3f}, "
           f"PRA {ps['pra']:.3f}. Worst single-stat change in any test season (all games): {worst * 100:+.2f}%.", "",
           "| season | " + " | ".join(LABEL[s] for s in SHOW) + " | first 15: " + " | ".join(LABEL[s] for s in SHOW) + " |",
           "|---|" + "---|" * (2 * len(SHOW))]
    for s, v in verdict.items():
        md.append(f"| {s} | " + " | ".join(f"{v['all'][k] * 100:+.2f}%" for k in SHOW) + " | "
                  + " | ".join(f"{v['early'][k] * 100:+.2f}%" for k in SHOW) + " |")
    md += ["", f"**Result: {'PASS: candidate for promotion after the season-start freeze (Nov 3, user go)' if ok else 'FAIL: keep the current model'}.**",
           f"Settings: MIN_CARRY_WEIGHT={w}, MIN_ROLE_RESET={r}, scale_bench {kw or 'defaults'}."]
    (ROOT / "reports" / "m3_minutes_role.md").write_text("\n".join(md) + "\n", encoding="utf-8")
    print("\n".join(md))


if __name__ == "__main__":
    main()
