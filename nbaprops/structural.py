"""Structural baseline ("DARKO-lite", spec §1, §5, §7 baseline c): padded, decayed per-minute component
rates × decayed minutes. No ML, no context adjustments. Same code for backtests and the daily pipeline.

    rate_c = (Σ w_g·x_g + k_c·prior_c) / (Σ w_g·n_g + k_c),   w_g = 0.5^(games_ago / h_c)

- Counts (FG2A, FG3A, FTA, OREB, DREB, AST, STL, BLK, TOV) are per minute (n_g = minutes played).
  The spec gives k_c in opportunity units (possessions, missed shots, ...); `padding_minutes` converts
  them to minutes using league opportunities per player-minute from the tuning seasons.
- Makes use padded percentages (n_g = attempts): FG2M = FG2A·FG2%, FG3M = FG3A·FG3%, FTM = FTA·FT%.
  Points = 2·FG2M + 3·FG3M + FTM; combos are sums of projected components.
- Minutes = decayed mean of minutes played (h = 2 games, no padding). Players with no history get the
  minutes prior of their draft bucket (lottery / first / second / undrafted), fitted on 2021-25 rookies'
  first 10 games (`fit_rookie_minutes`).
- History = regular/play-in/playoff games played (min > 0) whose team-game passed the data quality
  gate. Only games on earlier dates are used (asof_ts = tip − 60 min; nobody plays twice a day).
- prior_c = position-group (G/F/C) pooled rate over the trailing 365 days before the game date.
- Season carryover (§1.5): at a player's first game of a new season, carried-over sums are multiplied
  by (1 − SEASON_PULL), an extra pull toward the prior. Minutes restart from a long-memory
  average (MIN_CARRY_*, h = 20 games, × 0.95), not the last 2-3 games of the previous season.
- Team changers (§1.3): for the first TEAM_CHANGE_GAMES games with a new team (team of the row vs team
  of the last game played, so offseason moves count once the row carries the current roster team),
  every k_c is halved and every h_c multiplied by 0.7.
- Confidence: low = no-history/rookie (< 10 career games), team-changer in first 5 games, or within
  3 games of returning from a 10+ team-game absence; medium = fewer than 5 games this season
  (carryover-dominated) or team-changer games 6-15; otherwise normal.
Not yet included (registry challengers): rookie draft/age/height regression for rates (§1.4),
role-change detector (§5.3), pace/opponent/context (§4).
"""
from __future__ import annotations

import numpy as np
import pandas as pd

SEASON_GAMES = 82
SEASON_PULL = 0.25           # [SP] spec §1.5
TEAM_CHANGE_GAMES = 15       # [SP] spec §1.3
TEAM_CHANGE_K = 0.5
TEAM_CHANGE_H = 0.7
ASOF_OFFSET = pd.Timedelta(minutes=60)
PRIOR_WINDOW = pd.Timedelta(days=365)
MIN_HALF_LIFE = 2.0          # DARKO minutes half-life (games), in season
# Offseason minutes carryover (tuned on 2022-23 opening games, scripts/backtest_cold_start.py): the in-season
# 2-game memory would carry end-of-season / playoff minutes into opening night, so at a new season the
# minutes estimate restarts from a long-memory (h = 20 games) average, scaled for early-season
# rotations. In-season dynamics (h = 2) are unchanged.
MIN_CARRY_HALF_LIFE = 20.0
MIN_CARRY_REGULAR_ONLY = False      # playoff minutes included: better on 2022-23
MIN_CARRY_SCALE = 0.95
# Challengers (scripts/backtest_minutes_role.py; None = current behaviour, which is what runs live):
#   MIN_CARRY_WEIGHT  the carried-over average counts as this many games at season start (current: the decayed game
#                     weight already accumulated, about 3.4 for a regular at h = 2).
#   MIN_ROLE_RESET    drop the carryover once this season's games (>= 2) average this many minutes away from it.
MIN_CARRY_WEIGHT: float | None = None
MIN_ROLE_RESET: float | None = None
HISTORY_TYPES = ("regular", "playin", "playoffs")
ABSENCE_GAMES = 10           # spec §2.4: return-from-injury when 10+ games missed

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
DRAFT_BUCKETS = ("lottery", "first", "second", "undrafted", "unknown")


def add_combos(df: pd.DataFrame, prefix: str = "") -> pd.DataFrame:
    p = prefix
    df[f"{p}reb"] = df[f"{p}oreb"] + df[f"{p}dreb"]
    df[f"{p}pra"] = df[f"{p}pts"] + df[f"{p}reb"] + df[f"{p}ast"]
    df[f"{p}pr"] = df[f"{p}pts"] + df[f"{p}reb"]
    df[f"{p}pa"] = df[f"{p}pts"] + df[f"{p}ast"]
    df[f"{p}ra"] = df[f"{p}reb"] + df[f"{p}ast"]
    return df


def player_key(nba_player_id: pd.Series, espn_player_id: pd.Series) -> pd.Series:
    """nba_player_id when mapped through the crosswalk, else 'e:<espn id>' (new players in the cloud)."""
    nba = pd.Series(nba_player_id).astype("Int64").astype("string")
    return nba.where(nba.notna(), "e:" + pd.Series(espn_player_id).astype(str)).astype(str)


def draft_bucket(bios: pd.DataFrame) -> pd.Series:
    rnd, num = bios["draft_round"], bios["draft_number"]
    return pd.Series(np.select([(rnd == 1) & (num <= 14), rnd == 1, rnd == 2], ["lottery", "first", "second"],
                               "undrafted"), index=bios.index)


def bio_frame(players: pd.DataFrame) -> pd.DataFrame:
    """player_key, pos_group, draft_bucket from player bios (players table and/or ESPN-only bios)."""
    b = players.copy()
    if "player_key" not in b:
        b["player_key"] = player_key(b["nba_player_id"], b.get("espn_player_id"))
    b["pos_group"] = b["position"].map(POS_GROUP)
    b["draft_bucket"] = draft_bucket(b)
    return b.drop_duplicates("player_key")[["player_key", "pos_group", "draft_bucket", "draft_year"]]


def team_game_numbers(games: pd.DataFrame) -> pd.DataFrame:
    """(game_id, team) -> team_game_no: the team's game count within the season, in tip order."""
    tg = pd.concat([games[["game_id", "season", "tip_utc", "home"]].rename(columns={"home": "team"}),
                    games[["game_id", "season", "tip_utc", "away"]].rename(columns={"away": "team"})])
    tg = tg.sort_values("tip_utc")
    tg["team_game_no"] = tg.groupby(["season", "team"]).cumcount()
    return tg[["game_id", "team", "team_game_no"]]


def prepare(player_games: pd.DataFrame, games: pd.DataFrame, players: pd.DataFrame) -> pd.DataFrame:
    """One row per (game, player) with timing, bio, team game number and the played/history flag.

    Rows with is_target=True (live projections) carry the player's current team and no stats.
    """
    g = games[["game_id", "season", "season_type", "game_date", "tip_utc"]]
    df = player_games.merge(g, on="game_id", how="inner")
    if "is_target" not in df:
        df["is_target"] = False
    df["is_target"] = df["is_target"].fillna(False).astype(bool)
    df = df[df["season_type"].isin(HISTORY_TYPES) | df["is_target"]].copy()
    df["player_key"] = player_key(df["nba_player_id"], df["espn_player_id"])
    bios = bio_frame(players)
    df = df.merge(bios, on="player_key", how="left")
    df["pos_group"] = df["pos_group"].fillna("F")
    df["draft_bucket"] = df["draft_bucket"].fillna("unknown")
    df = df.merge(team_game_numbers(games), on=["game_id", "team"], how="left")
    df["game_date"] = pd.to_datetime(df["game_date"])
    df["played"] = (~df["did_not_play"].fillna(True).astype(bool) & (df["min"].fillna(0) > 0)
                    & ~df["dq_flag"].fillna(False).astype(bool) & ~df["is_target"])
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


def fit_rookie_minutes(df: pd.DataFrame, seasons: list[str], first_n: int = 10) -> dict[str, float]:
    """Mean minutes over the first `first_n` games played by no-history players, by draft bucket.

    No-history = first game in our data falls in `seasons`, excluding the first season of data
    (where everyone is new) unless the player was drafted that summer.
    """
    h = df[df["played"]]
    first_season = h.groupby("player_key")["season"].min()
    data_start = df["season"].min()
    new = first_season[first_season.isin(seasons)]
    start_year = new.str[:4].astype(int)
    dy = h.drop_duplicates("player_key").set_index("player_key")["draft_year"].reindex(new.index)
    new = new[(new != data_start) | (dy == start_year)]
    r = h[h["player_key"].isin(new.index)]
    r = r[r["season"] == r["player_key"].map(new)].groupby("player_key").head(first_n)
    out = r.groupby("draft_bucket")["min"].mean().to_dict()
    out["unknown"] = float(r["min"].mean())
    return {b: float(out.get(b, out["unknown"])) for b in DRAFT_BUCKETS}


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


def project(df: pd.DataFrame, kmin: dict[str, float], rookie_min: dict[str, float],
            team_change_rule: bool = True, k_scale: dict[str, float] | None = None,
            h_scale: dict[str, float] | None = None) -> pd.DataFrame:
    """Structural projections (proj_*) and confidence for every row of `df` (from `prepare`).
    k_scale / h_scale multiply a component's padding / half-life (keys: COUNTS and PCTS names)."""
    df = df.merge(position_priors(df), on=["pos_group", "game_date"], how="left")

    cnt = list(COUNTS)
    ks, hs = k_scale or {}, h_scale or {}       # per-component multipliers (Milestone 4 tuning); 1 = spec default
    k_c = np.array([kmin[c] * ks.get(c, 1.0) for c in cnt])
    h_c = np.array([COUNTS[c][2] * hs.get(c, 1.0) for c in cnt], dtype=float)
    k_p = np.array([v[2] * ks.get(p, 1.0) for p, v in PCTS.items()], dtype=float)
    h_p = np.array([v[3] * hs.get(p, 1.0) for p, v in PCTS.items()], dtype=float)
    d_c, d_p = 0.5 ** (1 / h_c), 0.5 ** (1 / h_p)
    f_c, f_p = 0.5 ** (1 / (TEAM_CHANGE_H * h_c)), 0.5 ** (1 / (TEAM_CHANGE_H * h_p))
    d_m = 0.5 ** (1 / MIN_HALF_LIFE)
    d_l = 0.5 ** (1 / MIN_CARRY_HALF_LIFE)

    X = df[cnt].to_numpy(float)
    MIN = df["min"].to_numpy(float)
    MK = df[[v[0] for v in PCTS.values()]].to_numpy(float)
    AT = df[[v[1] for v in PCTS.values()]].to_numpy(float)
    PC = df[[f"prior_{c}" for c in cnt]].to_numpy(float)
    PP = df[[f"prior_{p}" for p in PCTS]].to_numpy(float)
    played = df["played"].to_numpy()
    season = df["season"].to_numpy()
    team = df["team"].to_numpy()
    tgn = df["team_game_no"].to_numpy(float)
    rmin = df["draft_bucket"].map(rookie_min).to_numpy(float)
    carry_ok = (df["season_type"] == "regular").to_numpy() if MIN_CARRY_REGULAR_ONLY else np.ones(len(df), bool)

    n = len(df)
    rate = np.full((n, len(cnt)), np.nan)
    pct = np.full((n, len(PCTS)), np.nan)
    mins = np.full(n, np.nan)
    info = {k: np.zeros(n, dtype=int) for k in ("n_hist", "n_season", "tc_games", "games_missed")}
    since_ret = np.full(n, -1)
    tc_flag = np.zeros(n, dtype=bool)
    prev_team = np.full(n, None, dtype=object)
    for _, idx in df.groupby("player_key", sort=False).indices.items():
        sx = np.zeros(len(cnt)); sn = np.zeros(len(cnt))
        sm = np.zeros(len(PCTS)); sa = np.zeros(len(PCTS))
        smin = sw = slong = swlong = 0.0
        ssm = ssw = 0.0                                # this season only (role-reset challenger)
        carry_avg, season_min_sum, reset_done = np.nan, 0.0, False
        last_season = last_team = tc_team = None
        last_tgn = np.nan
        games = season_games = tc_count = 0
        ret = None                                     # played games since a 10+ game absence
        for i in idx:                                  # rows are in tip order
            if last_season is not None and season[i] != last_season:
                pull = 1 - SEASON_PULL
                sx *= pull; sn *= pull; sm *= pull; sa *= pull
                if swlong > 0:                         # restart minutes from the long-memory average
                    carry_avg = MIN_CARRY_SCALE * slong / swlong
                    if MIN_CARRY_WEIGHT is not None:
                        sw = MIN_CARRY_WEIGHT
                    smin = carry_avg * sw
                ssm = ssw = season_min_sum = 0.0
                reset_done = False
                last_season, season_games, last_tgn, ret = season[i], 0, np.nan, None
            if last_team is not None and team[i] != last_team and team[i] != tc_team:
                tc_team, tc_count = team[i], 0         # new team (trade or offseason move)
            tc = team_change_rule and tc_team == team[i] and tc_count < TEAM_CHANGE_GAMES
            missed = int(tgn[i] - last_tgn - 1) if team[i] == last_team and not np.isnan(last_tgn) else 0
            ret_i = 0 if missed >= ABSENCE_GAMES else ret

            kk = TEAM_CHANGE_K if tc else 1.0
            rate[i] = (sx + kk * k_c * PC[i]) / (sn + kk * k_c)
            pct[i] = (sm + kk * k_p * PP[i]) / (sa + kk * k_p)
            if (MIN_ROLE_RESET is not None and not reset_done and season_games >= 2 and not np.isnan(carry_avg)
                    and abs(season_min_sum / season_games - carry_avg) > MIN_ROLE_RESET):
                smin, sw, reset_done = ssm, ssw, True    # new role: this season's games only from here on
            mins[i] = smin / sw if sw > 0 else rmin[i]
            info["n_hist"][i], info["n_season"][i] = games, season_games
            info["tc_games"][i], info["games_missed"][i] = (tc_count if tc else 0), missed
            since_ret[i] = -1 if ret_i is None else ret_i
            tc_flag[i], prev_team[i] = tc, last_team

            if played[i]:
                dc, dp = (f_c, f_p) if tc else (d_c, d_p)
                sx = sx * dc + X[i]; sn = sn * dc + MIN[i]
                sm = sm * dp + MK[i]; sa = sa * dp + AT[i]
                smin = smin * d_m + MIN[i]; sw = sw * d_m + 1.0
                ssm = ssm * d_m + MIN[i]; ssw = ssw * d_m + 1.0; season_min_sum += MIN[i]
                if carry_ok[i]:
                    slong = slong * d_l + MIN[i]; swlong = swlong * d_l + 1.0
                last_season, last_team, last_tgn = season[i], team[i], tgn[i]
                games += 1; season_games += 1
                if tc:
                    tc_count += 1
                ret = None if ret_i is None or ret_i + 1 > 5 else ret_i + 1

    out = df[["game_id", "player_key", "nba_player_id", "espn_player_id", "player_name", "team", "season",
              "season_type", "game_date", "tip_utc", "pos_group", "draft_bucket", "played", "is_target"]].copy()
    out["asof_ts"] = out["tip_utc"] - ASOF_OFFSET
    for k, v in info.items():
        out[k] = v
    out["games_since_return"] = np.where(since_ret >= 0, since_ret, np.nan)
    out["team_changer"] = tc_flag
    out["prev_team"] = prev_team
    out["proj_min"] = mins
    for j, c in enumerate(cnt):
        out[f"proj_{c}"] = out["proj_min"] * rate[:, j]
    for j, p in enumerate(PCTS):
        out[f"proj_{p}"] = pct[:, j]
    out["proj_fg2m"] = out["proj_fg2a"] * out["proj_fg2_pct"]
    out["proj_fg3m"] = out["proj_fg3a"] * out["proj_fg3_pct"]
    out["proj_ftm"] = out["proj_fta"] * out["proj_ft_pct"]
    out["proj_pts"] = 2 * out["proj_fg2m"] + 3 * out["proj_fg3m"] + out["proj_ftm"]
    out = add_combos(out, "proj_")
    out["confidence"], out["confidence_reason"] = confidence(out)
    return out


def confidence(p: pd.DataFrame) -> tuple[pd.Series, pd.Series]:
    low = {"rookie/no history": p["n_hist"] < 10,
           "team change (first 5)": p["team_changer"] & (p["tc_games"] < 5),
           "return from 10+ game absence": p["games_since_return"] <= 2}
    med = {"early season (carryover)": p["n_season"] < 5,
           "team change (games 6-15)": p["team_changer"]}
    level = pd.Series("normal", index=p.index)
    reason = pd.Series("", index=p.index)
    for lvl, rules in (("medium", med), ("low", low)):
        hit = pd.concat(rules, axis=1)
        any_ = hit.any(axis=1)
        level[any_] = lvl
        reason[any_] = hit[any_].apply(lambda r: "; ".join(k for k, v in r.items() if v), axis=1)
    return level, reason


def naive_baselines(df: pd.DataFrame) -> pd.DataFrame:
    """Season-to-date average (sa_*) and last-10 average (l10_*) over earlier games played."""
    h = add_combos(df[df["played"]].copy())
    h = h[["game_id", "player_key", "season"] + STATS]
    g = h.groupby(["player_key", "season"])[STATS]
    sa = g.transform(lambda s: s.shift(1).expanding().mean()).add_prefix("sa_")
    l10 = h.groupby("player_key")[STATS].transform(lambda s: s.shift(1).rolling(10, min_periods=1).mean())
    return pd.concat([h[["game_id", "player_key"]], sa, l10.add_prefix("l10_")], axis=1)
