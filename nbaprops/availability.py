"""Opening-night stopgaps until the Milestone 5 P(play) table and Milestone 6 minutes model replace them.

1. Appearance share: P(play) for roster players NOT on the injury report = share of his last 10 games
   in which he was active (listed in the ESPN box, played or DNP) that he appeared in (min > 0). The
   user's spec said "team's last 10 games"; counting every team game (unlisted = miss) was tested and
   is kept as denominator="team", but it treats games missed injured as misses, so healthy stars back
   from an injury (and opening night after a late-season injury) got P(play) ~0.5: on 2022-23 (tuning)
   Brier 0.134 vs 0.109 for active games only, 0.364 vs 0.211 for players back from a 10+ game absence.
   Unlisted players are healthy by definition (the official report covers injuries and two-way / G League
   assignments), so "given active, does he get in?" is the right question.
   While this season has fewer than 10 such games, the rest are filled at his rate over his last
   CARRY_SLOTS earlier-season games (opening-night carryover; 82 chosen on 2022-23, a one-for-one
   10-game carryover was worse than P(play) = 1 in the first 5 games: end-of-season and playoff rotations).
   No history at all -> draft-bucket prior. Team-games that failed the data quality gate are skipped.
2. Team minutes scaling: per team-game, expected minutes Σ P(play)·proj_min are scaled to 240; every
   counting projection is scaled by the same factor (rates and percentages unchanged), minutes capped at 48.
   NOT used by the pipeline: it made minutes MAE worse in every season and population tested
   (reports/m3_stopgaps.md). Kept for the backtest and as a reference for the Milestone 6 minutes model.
"""
from __future__ import annotations

import numpy as np
import pandas as pd

from nbaprops import structural as st

WINDOW = 10
CARRY_SLOTS = 82             # tuned on 2022-23 (scripts/backtest_stopgaps.py)
TEAM_MINUTES = 240.0
MAX_MINUTES = 48.0
SCALED = ["min", "fg2a", "fg3a", "fta", "fg2m", "fg3m", "ftm", "oreb", "dreb", "reb", "ast", "stl", "blk", "tov",
          "pts", "pra", "pr", "pa", "ra"]


def _team_slots(games: pd.DataFrame, df: pd.DataFrame, types=st.HISTORY_TYPES) -> dict[str, tuple]:
    """team -> (tip times ns, game ids, seasons) of its games of `types`, excluding DQ-flagged team-games."""
    g = games[games["season_type"].isin(types)]
    tg = pd.concat([g[["game_id", "season", "tip_utc", "home"]].rename(columns={"home": "team"}),
                    g[["game_id", "season", "tip_utc", "away"]].rename(columns={"away": "team"})])
    bad = df.loc[df["dq_flag"].fillna(False).astype(bool) & ~df["is_target"], ["game_id", "team"]].drop_duplicates()
    tg = tg.merge(bad.assign(_bad=True), on=["game_id", "team"], how="left")
    tg = tg[tg["_bad"].isna()].sort_values("tip_utc")
    return {t: (pd.to_datetime(d["tip_utc"], utc=True).astype("int64").to_numpy(), d["game_id"].to_numpy(),
                d["season"].to_numpy()) for t, d in tg.groupby("team")}


def appearance_share(df: pd.DataFrame, games: pd.DataFrame, prior: dict[str, float], carry_slots: int | None = CARRY_SLOTS,
                     types=st.HISTORY_TYPES, rows: np.ndarray | None = None, denominator: str = "listed") -> pd.DataFrame:
    """For every row of `df` (from structural.prepare): app_share (shrunk to the prior when < 10 slots),
    app_slots (games in the window) and app_n (appearances among them). Uses only games before the row.

    carry_slots: when this season has < 10 slots, the rest are filled at the appearance rate of the last
    `carry_slots` earlier-season slots (None = just the most recent earlier slots, one for one).
    types: game types that count as slots. rows: boolean mask of rows to compute (default all; others 0).
    denominator: "listed" (default) = only games the player was listed in the box for (active, any team);
    "team" = all team games of his stints, so games missed inactive/injured count as misses."""
    slots = _team_slots(games, df, types)
    tip = pd.to_datetime(df["tip_utc"], utc=True).astype("int64").to_numpy()
    team = df["team"].to_numpy()
    season = df["season"].to_numpy()
    hist = (~df["is_target"] & ~df["dq_flag"].fillna(False).astype(bool)).to_numpy()
    played = df["played"].to_numpy()
    gid = df["game_id"].to_numpy()
    pri = df["draft_bucket"].map(prior).fillna(prior["unknown"]).to_numpy(float)
    reach = max(WINDOW, carry_slots or 0)
    ok_type = df["season_type"].isin(types).to_numpy()
    want = np.ones(len(df), bool) if rows is None else np.asarray(rows, bool)
    share, n_slots, n_app = np.zeros(len(df)), np.zeros(len(df), int), np.zeros(len(df), int)
    for _, idx in df.groupby("player_key", sort=False).indices.items():
        idx = idx[np.argsort(tip[idx], kind="stable")]
        stints: list[list] = []                 # [team, first tip, last tip], listings before the row
        seen: set[str] = set()
        j = 0
        lst = idx[hist[idx]]
        for i in idx:
            while j < len(lst) and tip[lst[j]] < tip[i]:
                k = lst[j]
                if stints and stints[-1][0] == team[k]:
                    stints[-1][2] = tip[k]
                else:
                    stints.append([team[k], tip[k], tip[k]])
                if played[k]:
                    seen.add(gid[k])
                j += 1
            if not want[i]:
                continue
            ids_, ss_ = [], []                  # most recent first
            if denominator == "listed":         # listings before the row, of `types` (DQ rows already out)
                done = lst[:j][ok_type[lst[:j]]][::-1][:reach]
                ids_, ss_ = list(gid[done]), list(season[done])
            for s in (range(len(stints) - 1, -1, -1) if denominator == "team" else ()):
                t, a, b = stints[s]
                if t not in slots:
                    continue
                tips, ids, sea = slots[t]
                open_ = s == len(stints) - 1 and t == team[i]
                lo = np.searchsorted(tips, a, "left")
                hi = np.searchsorted(tips, tip[i], "left") if open_ else np.searchsorted(tips, b, "right")
                lo = max(lo, hi - (reach - len(ids_)))
                ids_ += list(ids[lo:hi][::-1]); ss_ += list(sea[lo:hi][::-1])
                if len(ids_) >= reach:
                    break
            app = np.array([x in seen for x in ids_], dtype=float)
            cur = np.array([x == season[i] for x in ss_], dtype=bool)
            if carry_slots is None or cur[:WINDOW].sum() >= WINDOW:
                w = app[:WINDOW]
                share[i] = (w.sum() + pri[i] * (WINDOW - len(w))) / WINDOW
                n_slots[i], n_app[i] = len(w), int(w.sum())
            else:
                c, prev = app[cur][:WINDOW], app[~cur][:carry_slots]
                rate = prev.mean() if len(prev) else pri[i]
                share[i] = (c.sum() + rate * (WINDOW - len(c))) / WINDOW
                n_slots[i], n_app[i] = len(c) + min(len(prev), WINDOW - len(c)), int(c.sum())
    return pd.DataFrame({"app_share": share, "app_slots": n_slots, "app_n": n_app}, index=df.index)


def fit_share_prior(share: pd.DataFrame, df: pd.DataFrame, seasons: list[str]) -> dict[str, float]:
    """Appearance rate of new players in their first (< 10 slot) games, by draft bucket. Pass the rows that
    match the denominator (active listings for "listed")."""
    d = df.join(share, how="inner")
    first = d[(d["app_slots"] < WINDOW) & d["season"].isin(seasons)]
    first = first[first["season"] != df["season"].min()]          # first season of data: everyone is new
    first = first[first["player_key"].map(d.groupby("player_key")["season"].min()) == first["season"]]
    out = first.groupby("draft_bucket")["played"].mean().to_dict()
    out["unknown"] = float(first["played"].mean())
    return {b: float(out.get(b, out["unknown"])) for b in st.DRAFT_BUCKETS}


def scale_team_minutes(p: pd.DataFrame, target: float = TEAM_MINUTES, cap: float = MAX_MINUTES) -> pd.DataFrame:
    """Scale proj_* per (game, team) so Σ p_play·proj_min = target. Adds min_scale."""
    p = p.copy()
    exp = (p["p_play"] * p["proj_min"]).groupby([p["game_id"], p["team"]]).transform("sum")
    s = (target / exp).where(exp > 0, 1.0)
    s = np.minimum(s, cap / p["proj_min"].where(p["proj_min"] > 0)).fillna(s)
    for c in SCALED:
        if f"proj_{c}" in p:
            p[f"proj_{c}"] = p[f"proj_{c}"] * s
    p["min_scale"] = s
    return p


HIGH_GAMES = 82


def minutes_high(df: pd.DataFrame, n: int = HIGH_GAMES) -> pd.Series:
    """Rolling 'season high': max minutes over the player's last `n` games played before each row
    (crosses the season boundary, so opening night uses last season's high). NaN with no history."""
    mins, played = df["min"].to_numpy(float), df["played"].to_numpy()
    out = np.full(len(df), np.nan)
    for _, idx in df.groupby("player_key", sort=False).indices.items():
        hist: list[float] = []
        for i in idx:                                  # rows are in tip order (structural.prepare)
            if hist:
                out[i] = max(hist[-n:])
            if played[i]:
                hist.append(mins[i])
    return pd.Series(out, index=df.index)


def scale_bench(p: pd.DataFrame, fixed_min: float = 28.0, target: float = TEAM_MINUTES, up: bool = True,
                min_p_play: float = 0.0, min_factor: float = 0.0) -> pd.DataFrame:
    """Per (game, team): players projected >= fixed_min keep their minutes; everyone else gets one common
    factor s so that Σ P(play)·minutes = target. Scaling up is capped at each player's rolling season high
    (`min_high`; no history -> not scaled up). s >= 0; if even everyone at the cap is short, all sit at the cap.
    Counting projections scale with each player's own minutes factor. up=False: only teams over target are
    scaled (down). Adds min_scale. Challengers (scripts/backtest_minutes_role.py; defaults = current): players with
    P(play) < min_p_play are neither counted nor scaled (fringe players); the factor never goes below min_factor."""
    p = p.copy()
    key = [p["game_id"], p["team"]]
    m, pp = p["proj_min"].fillna(0.0), p["p_play"]
    fringe = (pp < min_p_play).to_numpy()
    m = m.where(~fringe, 0.0)                          # fringe players: out of the sum, and left unscaled below
    fixed = m >= fixed_min
    cap = np.maximum(p["min_high"].fillna(m), m) if up else m
    need = (target - (pp * m).where(fixed, 0.0).groupby(key).transform("sum")).clip(lower=0)
    lo, hi = np.zeros(len(p)), np.full(len(p), 10.0)
    other = (~fixed).astype(float)
    for _ in range(40):                                # bisection on s, all team-games at once
        s = (lo + hi) / 2
        got = (pp * np.minimum(m * s, cap) * other).groupby(key).transform("sum")
        over = got.to_numpy() > need.to_numpy()
        hi, lo = np.where(over, s, hi), np.where(over, lo, s)
    sfac = (lo + hi) / 2 if up else np.maximum((lo + hi) / 2, min_factor)
    new = np.where(fixed, m, np.minimum(m * sfac, cap))
    f = pd.Series(np.where(m > 0, new / m.where(m > 0, 1.0), 1.0), index=p.index).where(~fringe, 1.0)
    for c in SCALED:
        if f"proj_{c}" in p:
            p[f"proj_{c}"] = p[f"proj_{c}"] * f
    p["min_scale"] = f
    return p
