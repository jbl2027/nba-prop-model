"""Overnight run: ingest completed box scores through the data quality gate, then grade projections.

- Games: the target date plus the two days before (idempotent catch-up if a run was missed), and
  every game with an open data-quality issue last checked >= 12 h ago ("retry later").
- cdn.nba.com fallback only where quality.cdn_available() (403 from GitHub Actions -> skipped);
  its nba_game_id comes from the cdn schedule.
- A missing ESPN box is logged to data_quality and skipped; nothing here raises on one bad game.
- Grading: every stored projection version for the ingested games; dq-flagged team-games are excluded.
"""
from __future__ import annotations

import datetime as dt
import logging

import numpy as np
import pandas as pd

from nbaprops import quality, structural as st, tables
from nbaprops.pipeline.inputs import season_of, slate
from nbaprops.sources import cdn_nba, espn

log = logging.getLogger(__name__)
RETRY_AFTER = dt.timedelta(hours=12)
INGEST_TYPES = ("regular", "playin", "playoffs", "preseason")   # preseason stored, never used as history
GRADE_STATS = st.STATS

_cdn_ids: dict | None = None


def nba_game_id(game: dict) -> str | None:
    """nba_game_id from the cdn.nba.com schedule (date + teams), only when cdn is reachable."""
    global _cdn_ids
    if not quality.cdn_available():
        return None
    if _cdn_ids is None:
        _cdn_ids = {}
        try:
            for d in cdn_nba.schedule()["gameDates"]:
                for g in d["games"]:
                    day = g.get("gameDateEst", "")[:10]
                    _cdn_ids[(day, g["homeTeam"]["teamTricode"], g["awayTeam"]["teamTricode"])] = g["gameId"]
        except Exception as e:  # noqa: BLE001 - schedule is optional
            log.warning("cdn schedule unavailable: %s", e)
    return _cdn_ids.get((game["game_date"], game["home"], game["away"]))


def games_to_ingest(store, target: dt.date, now_utc: dt.datetime) -> list[dict]:
    games = {}
    for d in (target - dt.timedelta(days=2), target - dt.timedelta(days=1), target):
        for g in slate(d):
            if g["completed"] and g["season_type"] in INGEST_TYPES and pd.Timestamp(g["tip_utc"]) < pd.Timestamp(now_utc):
                games[g["espn_game_id"]] = g
    dq = store.read("data_quality", "espn_game_id,status,last_checked_utc", {"status": "eq.open"})
    if len(dq):
        stale = dq[pd.to_datetime(dq["last_checked_utc"], utc=True) <= pd.Timestamp(now_utc) - RETRY_AFTER]
        known = store.read("games", "game_id,game_date,home,away,season_type,tip_utc,home_score,away_score",
                           {"game_id": f"in.({','.join(stale['espn_game_id'].unique())})"}) if len(stale) else pd.DataFrame()
        for r in known.to_dict("records"):
            if r["game_id"] not in games:
                d = dt.date.fromisoformat(str(r["game_date"])[:10])
                games[r["game_id"]] = {"espn_game_id": r["game_id"], "tip_utc": str(r["tip_utc"]),
                                       "season_type": r["season_type"], "home": r["home"], "away": r["away"],
                                       "home_score": r["home_score"], "away_score": r["away_score"],
                                       "completed": True, "season": season_of(d), "game_date": d.isoformat()}
    return list(games.values())


def ingest(store, games: list[dict], e2n: dict[str, int], n2e: dict[int, str]) -> dict:
    out = {k: [] for k in ("games", "player_games", "team_games", "game_lines", "data_quality")}
    for g in games:
        eid = g["espn_game_id"]
        nid = nba_game_id(g)
        try:
            res = quality.resolve_game(
                nid, eid, lambda refresh, eid=eid: espn.summary(eid), n2e,
                get_cdn=(lambda nid=nid: cdn_nba.boxscore(nid)) if nid else None,
                espn_aliases={k: v for k, v in e2n.items() if n2e.get(v) != k})
        except Exception as e:  # noqa: BLE001 - one bad game never blocks the run
            log.exception("ingest failed for %s", eid)
            out["data_quality"].append({"dq_id": f"{eid}::ingest_error:", "season": g["season"], "nba_game_id": nid,
                                        "espn_game_id": eid, "team": None, "nba_player_id": None,
                                        "check": "ingest_error", "detail": str(e)[:200], "status": "open",
                                        "resolution": None, "attempts": 1,
                                        "last_checked_utc": dt.datetime.now(dt.timezone.utc).isoformat()})
            continue
        built = tables.assemble_game(res, g, nid, g["season"])
        out["games"].append(built["game"])
        out["player_games"] += built["player_games"]
        out["team_games"] += built["team_games"]
        out["data_quality"] += [{**d, "season": g["season"]} for d in res["dq"]]
        if res["summary"]:   # closing line for games without a pregame snapshot (flagged as closing)
            rec = tables.line_record(built["game"], espn.pregame_line(eid, res["summary"], get_core=lambda: []),
                                     dt.datetime.now(dt.timezone.utc).isoformat(timespec="seconds"))
            if rec:
                out["game_lines"].append({**rec, "source": f"{rec['source']}_closing"})
    frames = {k: pd.DataFrame(v) for k, v in out.items()}
    if len(frames["player_games"]):
        frames["player_games"]["nba_player_id"] = frames["player_games"]["nba_player_id"].astype("Int64")
    # fixed issues: any previously open dq row for a re-ingested game that no longer reproduces -> fixed
    frames["data_quality"] = _close_resolved(store, frames["games"], frames["data_quality"])
    return frames


def _close_resolved(store, games: pd.DataFrame, dq: pd.DataFrame) -> pd.DataFrame:
    if not len(games):
        return dq
    prev = store.read("data_quality", "*", {"status": "eq.open", "espn_game_id": f"in.({','.join(games['game_id'])})"})
    if not len(prev):
        return dq
    still = set(dq["dq_id"]) if len(dq) else set()
    fixed = prev[~prev["dq_id"].isin(still)].assign(
        status="fixed", resolution="espn_retry", last_checked_utc=dt.datetime.now(dt.timezone.utc).isoformat())
    return pd.concat([dq, fixed], ignore_index=True)


def team_context_for(store, new_games: pd.DataFrame) -> pd.DataFrame:
    """Recompute schedule context for the seasons touched (needs the whole season's schedule)."""
    if not len(new_games):
        return pd.DataFrame()
    out = []
    for season in new_games["season"].unique():
        g = store.read("games", "game_id,season,season_type,game_date,tip_utc,home,away,venue_id,neutral_site,home_score",
                       {"season": f"eq.{season}"})
        g = g[g["home_score"].notna()].drop(columns="home_score")   # scheduled rows (no venue yet) are not context
        g = pd.concat([g, new_games[g.columns.intersection(new_games.columns)]], ignore_index=True)
        g = g.drop_duplicates("game_id", keep="last")
        g = g[g["season_type"].isin(st.HISTORY_TYPES)]
        g["tip_utc"] = pd.to_datetime(g["tip_utc"], utc=True)
        if len(g):
            ctx = tables.team_context(g)
            out.append(ctx[ctx["game_id"].isin(new_games["game_id"])])
    return pd.concat(out, ignore_index=True) if out else pd.DataFrame()


def prev_season(season: str) -> str:
    y = int(season[:4]) - 1
    return f"{y}-{(y + 1) % 100:02d}"


def season_avg_baseline(hist_games: pd.DataFrame, hist_pg: pd.DataFrame, game_ids, now_utc: dt.datetime) -> pd.DataFrame:
    """Season-average baseline for the dashboard (spec baseline a) for every player who played in `game_ids`:
    mean of his earlier games played this season (same definition as structural.naive_baselines); before
    his first game of a season, last season's average (source = last_season). No history -> no row."""
    g = hist_games[["game_id", "season", "season_type", "game_date", "tip_utc"]]
    df = hist_pg.merge(g, on="game_id")
    df = df[df["season_type"].isin(st.HISTORY_TYPES)].copy()
    df["player_key"] = st.player_key(df["nba_player_id"], df["espn_player_id"])
    for c in ("min", "fg2m", "fg3m", "ftm", "pts", "oreb", "dreb", "ast", "stl", "blk", "tov"):
        df[c] = pd.to_numeric(df[c])
    df["played"] = (~df["did_not_play"].fillna(True).astype(bool) & (df["min"].fillna(0) > 0)
                    & ~df["dq_flag"].fillna(False).astype(bool))
    df = df.sort_values(["tip_utc", "game_id", "player_key"]).reset_index(drop=True)
    nb = st.naive_baselines(df)
    h = st.add_combos(df[df["played"]].copy())
    n = h.groupby(["player_key", "season"]).cumcount()
    nb = nb.assign(n_games=n.values, season=h["season"].values, game_date=h["game_date"].values)
    nb = nb[nb["game_id"].isin(set(game_ids))]
    last = h.groupby(["player_key", "season"])[st.STATS].mean()
    out = []
    for r in nb.itertuples(index=False):
        if r.n_games > 0:
            vals, src, n_ = {s: getattr(r, f"sa_{s}") for s in st.STATS}, "this_season", r.n_games
        else:
            k = (r.player_key, prev_season(r.season))
            if k not in last.index:
                continue
            vals, src = last.loc[k].to_dict(), "last_season"
            n_ = int(((h["player_key"] == k[0]) & (h["season"] == k[1])).sum())
        out.append({"game_id": r.game_id, "player_key": r.player_key, "game_date": str(r.game_date)[:10],
                    "season": r.season, "method": "season_avg", "source": src, "n_games": int(n_),
                    **{f"b_{s}": float(v) for s, v in vals.items()}, "computed_utc": now_utc.isoformat(timespec="seconds")})
    return pd.DataFrame(out)


def grade(proj: pd.DataFrame, pg: pd.DataFrame, now_utc: dt.datetime) -> pd.DataFrame:
    """One grade row per stored projection; error = projection - actual for player-games that count."""
    if not len(proj):
        return pd.DataFrame()
    a = pg.copy()
    a["player_key"] = st.player_key(pd.to_numeric(a["nba_player_id"]), a["espn_player_id"])
    for c in ("min", "fg2m", "fg3m", "ftm", "pts", "oreb", "dreb", "ast", "stl", "blk", "tov"):
        a[c] = pd.to_numeric(a[c])
    a = st.add_combos(a)
    a["played"] = ~a["did_not_play"].astype(bool) & (a["min"].fillna(0) >= 1)
    a = a[["game_id", "player_key", "played", "dq_flag"] + GRADE_STATS].drop_duplicates(["game_id", "player_key"])
    g = proj[["run_id", "game_id", "player_key", "run_kind", "mode", "game_date", "p_play", "confidence"]
             + [f"proj_{s}" for s in GRADE_STATS]].merge(a, on=["game_id", "player_key"], how="left")
    g["played"] = g["played"].fillna(False).astype(bool)
    g["dq_excluded"] = g["dq_flag"].fillna(False).astype(bool)
    ok = g["played"] & ~g["dq_excluded"]
    for s in GRADE_STATS:
        g[f"act_{s}"] = g[s].where(g["played"])
        g[f"err_{s}"] = np.where(ok, g[f"proj_{s}"] - g[s], np.nan)
    g["graded_utc"] = now_utc.isoformat(timespec="seconds")
    cols = ["run_id", "game_id", "player_key", "run_kind", "mode", "game_date", "played", "dq_excluded", "p_play",
            "confidence"] + [f"act_{s}" for s in GRADE_STATS] + [f"err_{s}" for s in GRADE_STATS] + ["graded_utc"]
    return g[cols]
