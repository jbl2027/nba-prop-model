"""Milestone 6 minutes features (spec Section 2), all from games strictly before the target game.

Per player (rows of structural.prepare, tip order; history = games played):
  dm2/dm5/dm15   decayed minutes, half-lives 2/5/15 games          dstart  decayed start flag (h = 1)
  min_l1/min_l3  minutes last game / mean of last 3                pf_rate decayed fouls per minute (h = 10)
  days_off       days since his last game played                  since_dnp  his team games since his last DNP
  dnp10          share of his last 10 listings that were DNPs     pre_inj  dm15 at his last game before a 10+ absence
Per team-game:
  vac_out / vac_qd  decayed minutes (h = 5) of teammates ruled Out / of Q-D-P teammates x P(not play) (placeholder
                    table), from the as-of injury report; vac_G/F/C = the same split by position group
  team_spread (negative = favored), abs_spread, team_total (implied), b2b, days_rest, games_last_7d
Player-game: status (as-of report), age, month, team-change counters, return-from-injury counters and the
structural minutes projection.
"""
from __future__ import annotations

import numpy as np
import pandas as pd

from nbaprops import structural as st

PLACEHOLDER = {"Out": 0.0, "Doubtful": 0.08, "Questionable": 0.55, "Probable": 0.93, "Available": 1.0}
HALF = {"dm2": 2.0, "dm5": 5.0, "dm15": 15.0}


def player_features(df: pd.DataFrame) -> pd.DataFrame:
    n = len(df)
    mins = df["min"].to_numpy(float)
    pf = df["pf"].fillna(0).to_numpy(float) if "pf" in df else np.zeros(n)
    start = df["starter"].fillna(False).astype(bool).to_numpy(float) if "starter" in df else np.zeros(n)
    played = df["played"].to_numpy()
    listed = (~df["is_target"]).to_numpy()
    dnp = listed & ~played
    tgn = df["team_game_no"].to_numpy(float)
    date = df["game_date"].to_numpy("datetime64[D]")
    out = {k: np.full(n, np.nan) for k in ["dm2", "dm5", "dm15", "dstart", "min_l1", "min_l3", "pf_rate", "days_off",
                                           "since_dnp", "dnp10", "pre_inj"]}
    dec = {k: 0.5 ** (1 / h) for k, h in HALF.items()}
    d1, dpf = 0.5, 0.5 ** (1 / 10)
    for _, idx in df.groupby("player_key", sort=False).indices.items():
        s = {k: 0.0 for k in HALF}; w = {k: 0.0 for k in HALF}
        ss = ws = spf = smin = 0.0
        last, recent, lst = None, [], []
        last_dnp_tgn, pre_inj, last_tgn = None, np.nan, None
        for i in idx:
            if w["dm2"] > 0:
                for k in HALF:
                    out[k][i] = s[k] / w[k]
                out["dstart"][i] = ss / ws
                out["min_l1"][i] = recent[-1]
                out["min_l3"][i] = np.mean(recent[-3:])
                out["pf_rate"][i] = spf / smin if smin > 0 else np.nan
                out["days_off"][i] = (date[i] - last).astype(int)
            if lst:
                out["dnp10"][i] = np.mean(lst[-10:])
            if last_dnp_tgn is not None and not np.isnan(tgn[i]):
                out["since_dnp"][i] = tgn[i] - last_dnp_tgn
            if last_tgn is not None and not np.isnan(tgn[i]) and tgn[i] - last_tgn - 1 >= 10:
                pre_inj = out["dm15"][i]                     # returning from a 10+ game absence
            out["pre_inj"][i] = pre_inj
            if listed[i]:
                lst.append(float(dnp[i]))
                if dnp[i] and not np.isnan(tgn[i]):
                    last_dnp_tgn = tgn[i]
            if played[i]:
                for k in HALF:
                    s[k] = s[k] * dec[k] + mins[i]; w[k] = w[k] * dec[k] + 1
                ss = ss * d1 + start[i]; ws = ws * d1 + 1
                spf = spf * dpf + pf[i]; smin = smin * dpf + mins[i]
                last, last_tgn = date[i], tgn[i]
                recent.append(mins[i])
    return pd.DataFrame(out, index=df.index)


def team_features(d: pd.DataFrame, report: pd.DataFrame) -> pd.DataFrame:
    """Vacated minutes per (game, team) from the as-of report; d needs game_id, team, nba_player_id, pos_group, dm5."""
    r = report.merge(d[["game_id", "nba_player_id", "team", "dm5", "pos_group"]], on=["game_id", "nba_player_id", "team"],
                     how="left")
    r["p_not"] = 1 - r["status"].map(PLACEHOLDER).fillna(1.0)
    r["vac"] = r["p_not"] * r["dm5"].fillna(0)
    g = r.groupby(["game_id", "team"])
    out = pd.DataFrame({"vac_out": r[r["status"] == "Out"].groupby(["game_id", "team"])["vac"].sum(),
                        "vac_qd": r[r["status"] != "Out"].groupby(["game_id", "team"])["vac"].sum()})
    for p in ("G", "F", "C"):
        out[f"vac_{p}"] = r[r["pos_group"] == p].groupby(["game_id", "team"])["vac"].sum()
    return out.reindex(g.size().index).fillna(0.0).reset_index()


def own_vacated(d: pd.DataFrame) -> pd.Series:
    """A player's own contribution to his team's vacated minutes (to subtract: features are about teammates)."""
    return (1 - d["status"].map(PLACEHOLDER).fillna(1.0)) * d["dm5"].fillna(0)


def crowd(d: pd.DataFrame) -> pd.DataFrame:
    """Expected minutes of the player's teammates, knowable before tip: candidates = everyone listed for the
    team in its previous game plus everyone on today's report; weight = P(play) placeholder for today's status
    (1 if not listed), value = decayed minutes after the previous game (0.8 dm5 + 0.2 that game's minutes;
    report-only candidates: today's dm5). d needs game_id, team, tip_utc, player_key, listed, status, dm5, min.
    Returns (game_id, team, player_key) -> team_exp (all candidates) and own_exp (his own term)."""
    tg = d[["game_id", "team", "tip_utc"]].drop_duplicates(["game_id", "team"]).sort_values("tip_utc")
    tg["prev_game"] = tg.groupby("team")["game_id"].shift(1)
    prev = d[d["listed"]][["game_id", "team", "player_key", "dm5", "min"]].rename(columns={"game_id": "prev_game"})
    prev["v"] = 0.8 * prev["dm5"].fillna(prev["min"].fillna(0)) + 0.2 * prev["min"].fillna(0)
    cand = tg.merge(prev[["prev_game", "team", "player_key", "v"]], on=["prev_game", "team"])[["game_id", "team", "player_key", "v"]]
    rep = d[d["status"].notna()][["game_id", "team", "player_key", "status", "dm5"]]
    cand = cand.merge(rep[["game_id", "team", "player_key", "status"]], on=["game_id", "team", "player_key"], how="left")
    extra = rep.merge(cand[["game_id", "team", "player_key"]].assign(_c=1), on=["game_id", "team", "player_key"], how="left")
    extra = extra[extra["_c"].isna()].assign(v=lambda x: x["dm5"].fillna(0))[["game_id", "team", "player_key", "v", "status"]]
    cand = pd.concat([cand, extra], ignore_index=True)
    cand["w"] = cand["status"].map(PLACEHOLDER).fillna(1.0)
    cand["e"] = cand["w"] * cand["v"]
    team = cand.groupby(["game_id", "team"])["e"].sum().rename("team_exp").reset_index()
    own = cand[["game_id", "team", "player_key", "e"]].rename(columns={"e": "own_exp"})
    return team, own
