"""NCAAM M2 features (2026-11-19): point-in-time context for each D1 v D1 game, on top of the ratings walk.
Everything uses games on dates before the game's date only.
  ratings: pred_margin / pred_total / pred_poss / pred_eff_h / pred_eff_a (nbaprops/ncaab/ratings.py)
  roster:  rp (returning share of last season's minutes) and transfer-in share, per side
  form:    games played, season-to-date four factors (offense + defense), 3P rate and 3P% for and against, per side
  Colley:  win-based rating (Colley matrix, point in time), per side
  context: rest days, travel miles + elevation change for each side (team home venue -> game venue), neutral,
           conference game, postseason, month
"""
from __future__ import annotations

from pathlib import Path

import numpy as np
import pandas as pd
import scipy.linalg as sl

from .venues import haversine_mi

ROOT = Path(__file__).resolve().parents[2]
FF = ["efg", "tovr", "orbr", "ftr", "ppp"]


def _team_rows(x: pd.DataFrame) -> pd.DataFrame:
    """One row per team-game with own and opponent box stats (for season-to-date form)."""
    rows = []
    for s, o in (("h", "a"), ("a", "h")):
        t = pd.DataFrame({"game_id": x.game_id, "season": x.season, "game_date": x.game_date,
                          "team_id": x[f"{'home' if s == 'h' else 'away'}_id"], "ok": x.box_ok,
                          "won": (x.margin > 0) if s == "h" else (x.margin < 0)})
        for c in ("fgm", "fga", "fg3m", "fg3a", "ftm", "fta", "oreb", "dreb", "tov", "poss"):
            t[f"o_{c}"] = x[f"{s}_{c}"].to_numpy(); t[f"d_{c}"] = x[f"{o}_{c}"].to_numpy()
        t["o_pts"] = (x.home_score if s == "h" else x.away_score).to_numpy()
        t["d_pts"] = (x.away_score if s == "h" else x.home_score).to_numpy()
        rows.append(t)
    return pd.concat(rows, ignore_index=True)


def form(x: pd.DataFrame) -> pd.DataFrame:
    """Season-to-date (before the game's date) team form: four factors for and against, 3P rate / %, games, rest."""
    t = _team_rows(x).sort_values(["season", "team_id", "game_date", "game_id"])
    num = [c for c in t.columns if c[:2] in ("o_", "d_")]
    t["ok"] = t.ok.fillna(False).astype(bool)
    t.loc[~t.ok, num] = 0.0
    t["ok"] = t.ok.astype(int)
    daily = t.groupby(["season", "team_id", "game_date"], as_index=False)[num + ["ok"]].sum()
    cum = daily.groupby(["season", "team_id"])[num + ["ok"]].cumsum() - daily[num + ["ok"]]     # before this date
    cum[["season", "team_id", "game_date"]] = daily[["season", "team_id", "game_date"]]
    f = cum
    for side in ("o", "d"):
        f[f"{side}_efg"] = (f[f"{side}_fgm"] + 0.5 * f[f"{side}_fg3m"]) / f[f"{side}_fga"]
        f[f"{side}_tovr"] = f[f"{side}_tov"] / f[f"{side}_poss"]
        f[f"{side}_orbr"] = f[f"{side}_oreb"] / (f[f"{side}_oreb"] + f[f"{'d' if side == 'o' else 'o'}_dreb"])
        f[f"{side}_ftr"] = f[f"{side}_ftm"] / f[f"{side}_fga"]
        f[f"{side}_ppp"] = f[f"{side}_pts"] / f[f"{side}_poss"]
        f[f"{side}_3par"] = f[f"{side}_fg3a"] / f[f"{side}_fga"]
        f[f"{side}_3pct"] = f[f"{side}_fg3m"] / f[f"{side}_fg3a"]
    f["games"] = f.ok
    # rest: days since the previous game date
    d = pd.to_datetime(daily.game_date)
    f["rest"] = (d - d.groupby([daily.season, daily.team_id]).shift(1)).dt.days
    keep = ["season", "team_id", "game_date", "games", "rest"] + [f"{s}_{k}" for s in ("o", "d") for k in FF + ["3par", "3pct"]]
    return f[keep]


def colley(x: pd.DataFrame) -> pd.DataFrame:
    """Point-in-time Colley rating per (season, team, date): from wins / losses on earlier dates."""
    out = []
    for s, g in x.groupby("season"):
        g = g.sort_values("game_date")
        teams = sorted(set(g.home_id) | set(g.away_id)); ix = {t: i for i, t in enumerate(teams)}; n = len(teams)
        C = 2 * np.eye(n); w = np.zeros(n); l = np.zeros(n)
        hi, ai = g.home_id.map(ix).to_numpy(), g.away_id.map(ix).to_numpy(); hw = (g.margin > 0).to_numpy()
        dates = g.game_date.to_numpy()
        for d in np.unique(dates):
            r = sl.cho_solve(sl.cho_factor(C), 1 + (w - l) / 2)
            today = np.flatnonzero(dates == d)
            for t in set(hi[today]) | set(ai[today]):
                out.append((s, teams[t], d, r[t]))
            for i in today:
                h, a = hi[i], ai[i]
                C[h, h] += 1; C[a, a] += 1; C[h, a] -= 1; C[a, h] -= 1
                if hw[i]: w[h] += 1; l[a] += 1
                else: w[a] += 1; l[h] += 1
    return pd.DataFrame(out, columns=["season", "team_id", "game_date", "colley"])


def travel(x: pd.DataFrame, home_games: pd.DataFrame | None = None) -> pd.DataFrame:
    """home_games: games used to find each team's home venue (default x; the live job adds last season)."""
    v = pd.read_csv(ROOT / "reference" / "ncaab_venues.csv", dtype={"venue_id": str}).set_index("venue_id")
    g = x[["game_id", "season", "venue_id", "home_id", "away_id", "neutral_site"]].copy()
    g["venue_id"] = g.venue_id.astype(str).str.replace(r"\.0$", "", regex=True)
    hsrc = (home_games if home_games is not None else x)[["season", "venue_id", "home_id", "neutral_site"]].copy()
    hsrc["venue_id"] = hsrc.venue_id.astype(str).str.replace(r"\.0$", "", regex=True)
    hg = hsrc[~hsrc.neutral_site.fillna(False).astype(bool)]
    home_v = hg.groupby(["season", "home_id"]).venue_id.agg(lambda s: s.value_counts().index[0])
    allh = hg.groupby("home_id").venue_id.agg(lambda s: s.value_counts().index[0])
    def hv(season, team):
        return home_v.get((season, team), allh.get(team))
    out = {"game_id": g.game_id}
    for side in ("home", "away"):
        tv = [hv(s, t) for s, t in zip(g.season, g[f"{side}_id"])]
        la1 = v.lat.reindex(tv).to_numpy(); lo1 = v.lon.reindex(tv).to_numpy(); el1 = v.elev.reindex(tv).to_numpy()
        la2 = v.lat.reindex(g.venue_id).to_numpy(); lo2 = v.lon.reindex(g.venue_id).to_numpy(); el2 = v.elev.reindex(g.venue_id).to_numpy()
        out[f"{side}_miles"] = haversine_mi(la1, lo1, la2, lo2)
        out[f"{side}_elev_gain"] = el2 - el1
        out[f"{side}_east"] = lo2 - lo1                          # > 0 = travelled east (time zones)
    v2 = pd.DataFrame(out)
    v2["venue_elev"] = v.elev.reindex(g.venue_id).to_numpy()
    return v2


def roster_before(keys: pd.DataFrame, roster: pd.DataFrame) -> pd.DataFrame:
    """keys (season, team_id, game_date) -> the team's latest roster values from an EARLIER date (rp, tin share)."""
    ro = roster.copy()
    ro["tin_share"] = ro.tin.map(lambda d: float(sum(d.values())) if isinstance(d, dict) else 0.0)
    ro = ro.sort_values(["game_date", "game_id"]).groupby(["season", "team_id", "game_date"], as_index=False).last()
    ro["d"] = pd.to_datetime(ro.game_date)
    k = keys.reset_index(drop=True).assign(_i=lambda z: range(len(z)), d=lambda z: pd.to_datetime(z.game_date))
    m = pd.merge_asof(k.sort_values("d"), ro[["season", "team_id", "d", "rp", "tin_share"]].sort_values("d"),
                      on="d", by=["season", "team_id"], allow_exact_matches=False)
    return m.sort_values("_i")[["rp", "tin_share"]].reset_index(drop=True)


def build(preds: pd.DataFrame, roster: pd.DataFrame, home_games: pd.DataFrame | None = None) -> pd.DataFrame:
    """preds = ratings.walk output (game rows incl. box + market columns + pred_*)."""
    x = preds.copy()
    fm = form(x); co = colley(x); tr = travel(x, home_games)
    for side in ("home", "away"):
        p = side[0]
        k = x[["season", f"{side}_id", "game_date"]].rename(columns={f"{side}_id": "team_id"})
        f = k.merge(fm, on=["season", "team_id", "game_date"], how="left").drop(columns=["season", "team_id", "game_date"])
        f.columns = [f"{p}_f_{c}" for c in f.columns]
        c = k.merge(co, on=["season", "team_id", "game_date"], how="left")["colley"].rename(f"{p}_colley")
        r = roster_before(k.reset_index(drop=True), roster)
        r.columns = [f"{p}_rp", f"{p}_tin"]
        x = pd.concat([x.reset_index(drop=True), f, c.reset_index(drop=True), r], axis=1)
    x = x.merge(tr, on="game_id", how="left")
    x["month"] = pd.to_datetime(x.game_date).dt.month
    x["post"] = (x.season_type == 3).astype(int)
    x["neutral"] = x.neutral_site.fillna(False).astype(int)
    x["conf"] = x.conference_game.fillna(False).astype(int)
    return x
