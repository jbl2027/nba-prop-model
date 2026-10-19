"""Milestone 7 rate features: teammate-out redistribution (spec Section 3) and team-level pace / opponent
features (spec Section 4). ESPN box-score components only (train/serve parity); all strictly pre-game.

Redistribution, per (game, team): candidates = players listed for the team in its previous game + players on
today's report (knowable before tip; never today's box listing). Each candidate's minutes v (as in
minutes.crowd), per-minute usage u = FGA + 0.44 FTA + TOV, assists a and rebounds r come from his latest
structural estimate; w = P(play) placeholder for today's status (1 if not listed).
  out_usage_sum   sum over teammates of (1 - w) u v            out_ast_share / out_reb_share   vacated share
  top_usage_out   the team's top-usage teammate (u v) has w < 0.5
  usage_gain      out_usage_sum x u_i^1.5 v_i / sum over active teammates of u^1.5 v (spec alpha = 1.5)
  ast_gain        0.6 x the primary ball-handler's a v when he is out and this player is the next-highest
                  active guard/wing by a (spec rule 4)
  reb_gain        each out big's r v: 2/3 to active bigs and 1/3 to everyone else, in proportion to v (rule 5)
Team level (h = 15 games, padded with k league-average games; league = all earlier games):
  pace (k = 4) of the team and the opponent, poss_game = pace_team x pace_opp / pace_league
  opponent defense allowed per game (k = 10): TOV per poss forced, FTA/FGA, 3PA/FGA, AST/FGM, OREB / missed
  FG allowed, the opponent's blocks per 2PA faced, points per poss allowed (no opponent 3P%, no DvP)
  opponent offense: OREB per own missed FG, missed FG per poss (rebound chances for this player's team)
"""
from __future__ import annotations

import numpy as np
import pandas as pd

from nbaprops.minutes import PLACEHOLDER

TEAM_H = 15.0
PACE_K, DEF_K = 4.0, 10.0


# ------------------------------------------------------------------ redistribution
def redistribution(d: pd.DataFrame) -> pd.DataFrame:
    """d: rows of every player-game with game_id, team, tip_utc, player_key, listed, status, pos_group, dm5, min,
    r_usg, r_ast, r_reb (per-minute structural estimates). Returns per (game_id, team, player_key) features."""
    tg = d[["game_id", "team", "tip_utc"]].drop_duplicates(["game_id", "team"]).sort_values("tip_utc")
    tg["prev_game"] = tg.groupby("team")["game_id"].shift(1)
    cols = ["player_key", "dm5", "min", "r_usg", "r_ast", "r_reb", "pos_group"]
    prev = d[d["listed"]][["game_id", "team"] + cols].rename(columns={"game_id": "prev_game"})
    prev["v"] = 0.8 * prev["dm5"].fillna(prev["min"].fillna(0)) + 0.2 * prev["min"].fillna(0)
    cand = tg.merge(prev, on=["prev_game", "team"])[["game_id", "team", "player_key", "v", "r_usg", "r_ast", "r_reb", "pos_group"]]
    rep = d[d["status"].notna()][["game_id", "team", "player_key", "status", "dm5", "r_usg", "r_ast", "r_reb", "pos_group"]]
    cand = cand.merge(rep[["game_id", "team", "player_key", "status"]], on=["game_id", "team", "player_key"], how="left")
    extra = rep.merge(cand[["game_id", "team", "player_key"]].assign(_c=1), on=["game_id", "team", "player_key"], how="left")
    extra = extra[extra["_c"].isna()].assign(v=lambda x: x["dm5"].fillna(0)).drop(columns=["_c", "dm5"])
    c = pd.concat([cand, extra], ignore_index=True)
    for k in ("r_usg", "r_ast", "r_reb"):
        c[k] = c[k].fillna(0.0)
    c["w"] = c["status"].map(PLACEHOLDER).fillna(1.0)
    c["U"], c["A"], c["R"] = c["r_usg"] * c["v"], c["r_ast"] * c["v"], c["r_reb"] * c["v"]
    c["Uout"], c["Aout"], c["Rout"] = (1 - c["w"]) * c["U"], (1 - c["w"]) * c["A"], (1 - c["w"]) * c["R"]
    c["active"] = c["w"] >= 0.5
    c["U15"] = np.where(c["active"], c["r_usg"] ** 1.5 * c["v"], 0.0)
    c["big"] = c["pos_group"] == "C"
    c["Rbig_out"] = np.where(c["big"], c["Rout"], 0.0)
    c["v_big_act"] = np.where(c["big"] & c["active"], c["v"], 0.0)
    c["v_act"] = np.where(c["active"], c["v"], 0.0)
    g = c.groupby(["game_id", "team"])
    t = g[["U", "A", "R", "Uout", "Aout", "Rout", "U15", "Rbig_out", "v_big_act", "v_act"]].sum().add_prefix("T_")
    # top-usage teammate and primary ball-handler per team-game
    top = c.loc[g["U"].idxmax(), ["game_id", "team", "player_key", "active"]].rename(columns={"player_key": "top_key", "active": "top_active"})
    hand = c[c["v"] >= 15]
    prim = hand.loc[hand.groupby(["game_id", "team"])["r_ast"].idxmax(), ["game_id", "team", "player_key", "active", "A"]]
    prim = prim.rename(columns={"player_key": "prim_key", "active": "prim_active", "A": "prim_A"})
    nxt = hand[hand["active"] & hand["pos_group"].isin(["G", "F"])].merge(prim[["game_id", "team", "prim_key"]], on=["game_id", "team"])
    nxt = nxt[nxt["player_key"] != nxt["prim_key"]]
    nxt = nxt.loc[nxt.groupby(["game_id", "team"])["r_ast"].idxmax(), ["game_id", "team", "player_key"]].rename(columns={"player_key": "next_key"})
    o = c.merge(t.reset_index(), on=["game_id", "team"]).merge(top, on=["game_id", "team"], how="left") \
         .merge(prim, on=["game_id", "team"], how="left").merge(nxt, on=["game_id", "team"], how="left")
    self_out = lambda col: o[f"T_{col}"] - o[col]                    # team total excluding this player
    o["out_usage_sum"] = self_out("Uout")
    o["out_ast_share"] = self_out("Aout") / o["T_A"].where(o["T_A"] > 0)
    o["out_reb_share"] = self_out("Rout") / o["T_R"].where(o["T_R"] > 0)
    o["top_usage_out"] = ((o["top_key"] != o["player_key"]) & ~o["top_active"].astype(bool)).astype(float)
    o["usage_gain"] = np.where(o["active"] & (o["T_U15"] > 0),
                               o["out_usage_sum"] * (o["r_usg"] ** 1.5 * o["v"]) / o["T_U15"].where(o["T_U15"] > 0), 0.0)
    o["ast_gain"] = np.where((o["player_key"] == o["next_key"]) & ~o["prim_active"].fillna(True).astype(bool),
                             0.6 * o["prim_A"].fillna(0), 0.0)
    rb = o["T_Rbig_out"] - np.where(o["big"], o["Rout"], 0.0)
    o["reb_gain"] = np.where(o["active"], rb * (2 / 3 * np.where(o["big"], o["v"] / o["T_v_big_act"].where(o["T_v_big_act"] > 0), 0.0)
                                                 + 1 / 3 * o["v"] / o["T_v_act"].where(o["T_v_act"] > 0)), 0.0)
    o["reb_gain"] = o["reb_gain"].fillna(0.0)
    keep = ["out_usage_sum", "out_ast_share", "out_reb_share", "top_usage_out", "usage_gain", "ast_gain", "reb_gain"]
    return o[["game_id", "team", "player_key"] + keep].drop_duplicates(["game_id", "team", "player_key"])


# ------------------------------------------------------------------ team pace / opponent
def _decayed(long: pd.DataFrame, cols: list[str], k: dict[str, float]) -> pd.DataFrame:
    """Pre-game decayed (h = TEAM_H) per-team means padded with k league-average games; league = expanding mean of
    all earlier dates. long: game_id, team, tip_utc, game_date, cols (per-game values)."""
    long = long.sort_values("tip_utc").reset_index(drop=True)
    day = long.groupby("game_date")[cols].agg(["sum", "count"])
    cum = {c: (day[(c, "sum")].cumsum().shift(1) / day[(c, "count")].cumsum().shift(1)) for c in cols}
    league = pd.DataFrame(cum)
    lg = league.reindex(long["game_date"]).to_numpy()
    dec = 0.5 ** (1 / TEAM_H)
    out = np.full((len(long), len(cols)), np.nan)
    for _, idx in long.groupby("team").indices.items():
        s = np.zeros(len(cols)); w = 0.0
        vals = long.loc[idx, cols].to_numpy(float)
        for j, i in enumerate(idx):
            kk = np.array([k[c] for c in cols])
            L = lg[i]
            out[i] = (s + kk * np.nan_to_num(L)) / (w + kk) if not np.isnan(L).all() else np.nan
            v = np.nan_to_num(vals[j])
            s = s * dec + v; w = w * dec + 1
    res = pd.DataFrame(out, columns=cols)
    res[[f"league_{c}" for c in cols]] = lg
    return pd.concat([long[["game_id", "team"]], res], axis=1)


def team_features(team_games: pd.DataFrame, games: pd.DataFrame) -> pd.DataFrame:
    """Per (game_id, team): own pace, opponent pace, expected possessions, opponent defense/offense features."""
    t = team_games.merge(games[["game_id", "tip_utc", "game_date"]], on="game_id")
    o = t[["game_id", "team", "fg2a", "fg2m", "fg3a", "fg3m", "fta", "oreb", "dreb", "ast", "tov", "blk", "pts", "poss"]] \
        .add_prefix("o_").rename(columns={"o_game_id": "game_id", "o_team": "opp"})
    t = t.merge(o, on=["game_id", "opp"])
    fga, fgm = t["fg2a"] + t["fg3a"], t["fg2m"] + t["fg3m"]
    ofga, ofgm = t["o_fg2a"] + t["o_fg3a"], t["o_fg2m"] + t["o_fg3m"]
    # per game, from team T's defensive view (what T allowed) and T's offense
    per = pd.DataFrame({"game_id": t["game_id"], "team": t["team"], "tip_utc": t["tip_utc"], "game_date": t["game_date"],
                        "pace": t["pace"],
                        "d_tov": t["o_tov"] / t["o_poss"], "d_ftr": t["o_fta"] / ofga, "d_3par": t["o_fg3a"] / ofga,
                        "d_ast": t["o_ast"] / ofgm, "d_orb": t["o_oreb"] / (ofga - ofgm), "d_blk": t["blk"] / t["o_fg2a"],
                        "d_ppp": t["o_pts"] / t["o_poss"],
                        "f_orb": t["oreb"] / (fga - fgm), "f_miss": (fga - fgm) / t["poss"]})
    cols = [c for c in per.columns if c not in ("game_id", "team", "tip_utc", "game_date")]
    k = {c: (PACE_K if c == "pace" else DEF_K) for c in cols}
    dec = _decayed(per, cols, k)
    opp = team_games[["game_id", "team", "opp"]]
    own = dec[["game_id", "team", "pace", "league_pace"]].rename(columns={"pace": "pace_team"})
    of_opp = dec[["game_id", "team"] + [c for c in cols if c != "pace"] + ["pace"]].rename(
        columns={"team": "opp", "pace": "pace_opp", **{c: f"opp_{c}" for c in cols if c != "pace"}})
    f = opp.merge(own, on=["game_id", "team"]).merge(of_opp, on=["game_id", "opp"])
    f["poss_game"] = f["pace_team"] * f["pace_opp"] / f["league_pace"]
    return f.drop(columns=["opp", "league_pace"])
