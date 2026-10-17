"""Structural baseline ("DARKO-lite", spec §1, §5, §7 baseline c): padded, decayed per-minute component
rates × decayed minutes. No ML, no context adjustments.

    rate_c = (Σ w_g·x_g + k_c·prior_c) / (Σ w_g·n_g + k_c),   w_g = 0.5^(games_ago / h_c)

- Counts (FG2A, FG3A, FTA, OREB, DREB, AST, STL, BLK, TOV) are per minute (n_g = minutes played).
  The spec gives k_c in opportunity units (possessions, missed shots, ...); `padding_minutes` converts
  them to minutes using league opportunities per player-minute from the tuning seasons.
- Makes use padded percentages (n_g = attempts): FG2M = FG2A·FG2%, FG3M = FG3A·FG3%, FTM = FTA·FT%.
  Points = 2·FG2M + 3·FG3M + FTM; combos are sums of projected components.
- Minutes = decayed mean of minutes played (h = 2 games, no padding); players with no history get the
  trailing mean minutes of debut appearances.
- History = games played (min > 0) whose team-game passed the data quality gate (dq_flag false).
  The most recent game has games_ago = 0. Only games on earlier dates are used (point-in-time:
  asof_ts = tip − 60 min, and nobody plays twice in a day).
- prior_c = position-group (G/F/C) pooled rate over the trailing 365 days before the game date.
- New season: carried-over sums are multiplied by (1 − SEASON_PULL), an extra pull toward the prior (§1.5).
Not yet included (registry challengers later): team-changer learning rate (§1.3), rookie draft prior
(§1.4), role-change detector (§5.3), pace/opponent/context (§4).
"""
from __future__ import annotations

import numpy as np
import pandas as pd

SEASON_GAMES = 82
SEASON_PULL = 0.25           # [SP] spec §1.5
ASOF_OFFSET = pd.Timedelta(minutes=60)
PRIOR_WINDOW = pd.Timedelta(days=365)
MIN_HALF_LIFE = 2.0          # DARKO minutes half-life (games)

# component: (padding k, opportunity unit, half-life in games). Spec §1 defaults; DARKO half-lives.
COUNTS = {
    "fg2a": (65, "poss", 17),                    # USG% padding, usage half-life
    "fg3a": (65, "poss", 13),                    # USG% padding, 3PA-share half-life
    "fta": (65, "poss", 17),                     # USG% padding, usage half-life
    "oreb": (35, "orb_opp", 54),
    "dreb": (40, "drb_opp", 46),
    "ast": (16, "ast_opp", 24),
    "stl": (500, "poss", 75),
    "blk": (21, "opp_fg2a", 41),
    "tov": (100, "usage", 1.1 * SEASON_GAMES),
}
# percentage: (makes, attempts, padding in attempts, half-life in games)
PCTS = {
    "fg2_pct": ("fg2m", "fg2a", 115, 31),        # [SP] h: no published 2P% half-life; DARKO points (31)
    "fg3_pct": ("fg3m", "fg3a", 240, 1.5 * SEASON_GAMES),
    "ft_pct": ("ftm", "fta", 60, 1.4 * SEASON_GAMES),
}
STATS = ["min", "pts", "reb", "ast", "fg3m", "stl", "blk", "tov", "pra", "pr", "pa", "ra"]
POS_GROUP = {"G": "G", "PG": "G", "SG": "G", "F": "F", "SF": "F", "PF": "F", "C": "C"}


def add_combos(df: pd.DataFrame, prefix: str = "") -> pd.DataFrame:
    p = prefix
    df[f"{p}reb"] = df[f"{p}oreb"] + df[f"{p}dreb"]
    df[f"{p}pra"] = df[f"{p}pts"] + df[f"{p}reb"] + df[f"{p}ast"]
    df[f"{p}pr"] = df[f"{p}pts"] + df[f"{p}reb"]
    df[f"{p}pa"] = df[f"{p}pts"] + df[f"{p}ast"]
    df[f"{p}ra"] = df[f"{p}reb"] + df[f"{p}ast"]
    return df


def prepare(player_games: pd.DataFrame, games: pd.DataFrame, players: pd.DataFrame) -> pd.DataFrame:
    """One row per (game, player) with game timing, position group and the played/history flag."""
    g = games[["game_id", "season", "season_type", "game_date", "tip_utc"]]
    df = player_games.merge(g, on="game_id", how="inner")
    df["player_key"] = np.where(df["nba_player_id"].notna(), df["nba_player_id"].astype("string"),
                                "e:" + df["espn_player_id"].astype(str))
    pos = dict(zip(players["nba_player_id"].astype("string"), players["position"].map(POS_GROUP)))
    df["pos_group"] = df["player_key"].map(pos).fillna("F")
    df["game_date"] = pd.to_datetime(df["game_date"])
    df["played"] = ~df["did_not_play"] & (df["min"].fillna(0) > 0) & ~df["dq_flag"]
    cols = list(COUNTS) + ["min", "fg2m", "fg3m", "ftm", "pts"]
    df[cols] = df[cols].fillna(0.0)
    return df.sort_values(["tip_utc", "game_id", "player_key"]).reset_index(drop=True)


def opportunity_rates(team_games: pd.DataFrame, games: pd.DataFrame) -> dict[str, float]:
    """League opportunities per player-minute (5 · team opportunities / team minutes)."""
    t = team_games.merge(games[["game_id", "n_ot"]], on="game_id")
    opp = t.merge(t[["game_id", "team", "fg2a", "fg2m", "fg3a", "fg3m"]].rename(columns=lambda c: f"o_{c}"),
                  left_on=["game_id", "opp"], right_on=["o_game_id", "o_team"])
    team_min = (240 + 25 * opp["n_ot"]).sum()
    fga, fgm = opp["fg2a"] + opp["fg3a"], opp["fg2m"] + opp["fg3m"]
    o_fga, o_fgm = opp["o_fg2a"] + opp["o_fg3a"], opp["o_fg2m"] + opp["o_fg3m"]
    per_min = lambda s: 5 * s.sum() / team_min
    return {
        "poss": per_min(opp["poss"]),
        "orb_opp": per_min(fga - fgm),
        "drb_opp": per_min(o_fga - o_fgm),
        "ast_opp": 4 * fgm.sum() / team_min,                 # teammates' FGM while on court
        "opp_fg2a": per_min(opp["o_fg2a"]),
        "usage": (fga + 0.44 * opp["fta"] + opp["tov"]).sum() / team_min,  # own usage plays
    }


def padding_minutes(opp_rates: dict[str, float]) -> dict[str, float]:
    return {c: k / opp_rates[unit] for c, (k, unit, _) in COUNTS.items()}


def position_priors(df: pd.DataFrame) -> pd.DataFrame:
    """Per (pos_group, game_date): pooled per-minute rates and percentages over [date − 365 d, date)."""
    h = df[df["played"]]
    sums = list(COUNTS) + ["min", "fg2m", "fg3m", "ftm"]
    daily = h.groupby(["pos_group", "game_date"])[sums].sum()
    dates = np.array(sorted(df["game_date"].unique()), dtype="datetime64[ns]")
    rows = []
    for grp, d in daily.groupby(level=0):
        d = d.droplevel(0).sort_index()
        cum = np.vstack([np.zeros(len(sums)), d.cumsum().to_numpy(float)])
        hi = np.searchsorted(d.index.values, dates, side="left")                 # days < date
        lo = np.searchsorted(d.index.values, dates - PRIOR_WINDOW.to_timedelta64(), side="left")
        win = pd.DataFrame(cum[hi] - cum[lo], columns=sums)
        out = pd.DataFrame({"pos_group": grp, "game_date": dates})
        for c in COUNTS:
            out[f"prior_{c}"] = win[c] / win["min"]
        for p, (m, a, _, _) in PCTS.items():
            out[f"prior_{p}"] = win[m] / win[a]
        rows.append(out)
    return pd.concat(rows, ignore_index=True)


def debut_minutes_prior(df: pd.DataFrame) -> pd.Series:
    """Trailing-365-day mean minutes of debut appearances (no earlier game in our data), by game_date."""
    h = df[df["played"]]
    first = h[~h.duplicated("player_key")]
    daily = first.groupby("game_date")["min"].agg(["sum", "count"]).sort_index()
    dates = np.array(sorted(df["game_date"].unique()), dtype="datetime64[ns]")
    cum = np.vstack([[0, 0], daily.cumsum().values])
    hi = np.searchsorted(daily.index.values, dates, side="left")
    lo = np.searchsorted(daily.index.values, dates - PRIOR_WINDOW.to_timedelta64(), side="left")
    s, n = (cum[hi] - cum[lo]).T
    return pd.Series(np.where(n > 0, s / np.maximum(n, 1), np.nan), index=pd.DatetimeIndex(dates))


def project(df: pd.DataFrame, kmin: dict[str, float]) -> pd.DataFrame:
    """Structural projections (proj_*) for every row of `df` (from `prepare`), using only earlier games."""
    df = df.merge(position_priors(df), on=["pos_group", "game_date"], how="left")
    df["prior_min"] = df["game_date"].map(debut_minutes_prior(df))

    cnt = list(COUNTS)
    k_c = np.array([kmin[c] for c in cnt])
    d_c = 0.5 ** (1 / np.array([COUNTS[c][2] for c in cnt]))
    k_p = np.array([v[2] for v in PCTS.values()], dtype=float)
    d_p = 0.5 ** (1 / np.array([v[3] for v in PCTS.values()]))
    d_m = 0.5 ** (1 / MIN_HALF_LIFE)

    X = df[cnt].to_numpy(float)
    MIN = df["min"].to_numpy(float)
    MK = df[[v[0] for v in PCTS.values()]].to_numpy(float)
    AT = df[[v[1] for v in PCTS.values()]].to_numpy(float)
    PC = df[[f"prior_{c}" for c in cnt]].to_numpy(float)
    PP = df[[f"prior_{p}" for p in PCTS]].to_numpy(float)
    played = df["played"].to_numpy()
    season = df["season"].to_numpy()

    n = len(df)
    rate = np.full((n, len(cnt)), np.nan)
    pct = np.full((n, len(PCTS)), np.nan)
    mins = np.full(n, np.nan)
    n_hist = np.zeros(n, dtype=int)
    for _, idx in df.groupby("player_key", sort=False).indices.items():
        sx = np.zeros(len(cnt)); sn = np.zeros(len(cnt))
        sm = np.zeros(len(PCTS)); sa = np.zeros(len(PCTS))
        smin = sw = 0.0
        last_season, games = None, 0
        for i in idx:                                  # rows are in tip order
            if last_season is not None and season[i] != last_season:
                pull = 1 - SEASON_PULL
                sx *= pull; sn *= pull; sm *= pull; sa *= pull
                last_season = season[i]
            rate[i] = (sx + k_c * PC[i]) / (sn + k_c)
            pct[i] = (sm + k_p * PP[i]) / (sa + k_p)
            mins[i] = smin / sw if sw > 0 else np.nan
            n_hist[i] = games
            if played[i]:
                # decay existing sums by one game, then add this game with weight 1 (games_ago = 0 next time)
                sx = sx * d_c + X[i]; sn = sn * d_c + MIN[i]
                sm = sm * d_p + MK[i]; sa = sa * d_p + AT[i]
                smin = smin * d_m + MIN[i]; sw = sw * d_m + 1.0
                last_season = season[i]
                games += 1

    out = df[["game_id", "player_key", "nba_player_id", "espn_player_id", "player_name", "team", "season",
              "season_type", "game_date", "tip_utc", "pos_group", "played"]].copy()
    out["asof_ts"] = out["tip_utc"] - ASOF_OFFSET
    out["n_hist"] = n_hist
    out["proj_min"] = np.where(np.isnan(mins), df["prior_min"].to_numpy(), mins)
    for j, c in enumerate(cnt):
        out[f"proj_{c}"] = out["proj_min"] * rate[:, j]
    for j, p in enumerate(PCTS):
        out[f"proj_{p}"] = pct[:, j]
    out["proj_fg2m"] = out["proj_fg2a"] * out["proj_fg2_pct"]
    out["proj_fg3m"] = out["proj_fg3a"] * out["proj_fg3_pct"]
    out["proj_ftm"] = out["proj_fta"] * out["proj_ft_pct"]
    out["proj_pts"] = 2 * out["proj_fg2m"] + 3 * out["proj_fg3m"] + out["proj_ftm"]
    return add_combos(out, "proj_")


def naive_baselines(df: pd.DataFrame) -> pd.DataFrame:
    """Season-to-date average (sa_*) and last-10 average (l10_*) over earlier games played."""
    h = add_combos(df[df["played"]].copy())
    h = h[["game_id", "player_key", "season"] + STATS]
    g = h.groupby(["player_key", "season"])[STATS]
    sa = g.transform(lambda s: s.shift(1).expanding().mean()).add_prefix("sa_")
    l10 = h.groupby("player_key")[STATS].transform(lambda s: s.shift(1).rolling(10, min_periods=1).mean())
    return pd.concat([h[["game_id", "player_key"]], sa, l10.add_prefix("l10_")], axis=1)
