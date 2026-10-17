"""Build canonical tables for one or more seasons from the raw store (run after backfill_download).

    python -m scripts.backfill_build --seasons 2025-26

Writes data/processed/<season>/*.parquet:
    games, player_games, team_games, game_lines, team_context, data_quality
    research_player_adv, research_team_adv (stats.nba.com advanced: research only, parity rule 7)
and data/processed/players.parquet (ESPN bio for every crosswalk player).
Box scores pass through the data quality gate (nbaprops/quality.py); flagged player-games keep
dq_flag=True and must be excluded from training and grading.
"""
from __future__ import annotations

import argparse
import datetime as dt
import logging
from pathlib import Path

import pandas as pd

from nbaprops import quality, rawstore, tables
from nbaprops.reference.arenas import VENUES
from nbaprops.sources import cdn_nba, espn
from scripts.build_crosswalk import espn_games
from scripts.backfill_download import NBA_SEASON_TYPES

log = logging.getLogger("build")
ROOT = Path(__file__).resolve().parents[1]
REF = ROOT / "reference"
OUT = ROOT / "data" / "processed"
RETRY_AFTER = dt.timedelta(hours=12)  # "retry later": re-download a flagged ESPN box at most twice a day


def _rs(d: dict, i: int = 0) -> pd.DataFrame:
    rs = d["resultSets"][i]
    return pd.DataFrame(rs["rowSet"], columns=rs["headers"])


def _nba(source: str, season: str, suffix: str = "") -> pd.DataFrame:
    frames = []
    for st in NBA_SEASON_TYPES:
        rec = rawstore.load(source, f"{season}_{st.replace(' ', '')}{suffix}")
        if rec:
            frames.append(_rs(rec["payload"]).assign(SEASON_TYPE=st))
    return pd.concat(frames, ignore_index=True) if frames else pd.DataFrame()


def summary_getter(gid: str):
    def get(refresh: bool) -> dict:
        rec = rawstore.load("espn/summary", gid)
        if rec and refresh:
            age = dt.datetime.now(dt.timezone.utc) - dt.datetime.fromisoformat(rec["fetched_at_utc"])
            refresh = age > RETRY_AFTER
        return rawstore.cached("espn/summary", gid, lambda: espn.summary(gid), refresh=refresh)
    return get


def build_season(season: str, nba_to_espn: dict[int, str], aliases: dict[str, int]) -> dict[str, pd.DataFrame]:
    tag = season.replace("-", "_")
    es = int(season[:4]) + 1
    sched = espn_games(es)
    sched = sched[sched["completed"] & sched["season_type"].isin(["regular", "playoffs", "playin"])]
    xw = pd.read_csv(REF / f"game_xwalk_{tag}.csv", dtype=str)
    e2n = dict(zip(xw["espn_game_id"], xw["nba_game_id"]))

    # independent reference minutes (stats.nba.com) for the blank-stats check
    p = _nba("nba_api/leaguegamelog", season, "_P")
    ref = {}
    for (gid, team), g in p.groupby(["GAME_ID", "TEAM_ABBREVIATION"]):
        ref.setdefault(gid, {})[team] = dict(zip(g["PLAYER_ID"].astype(int), g["MIN"].astype(float)))

    games, pgs, tgs, lines, dqs = [], [], [], [], []
    for i, srow in enumerate(sched.sort_values("tip_utc").to_dict("records")):
        eid = srow["espn_game_id"]
        nid = e2n.get(eid)
        res = quality.resolve_game(
            nid, eid, summary_getter(eid), nba_to_espn, ref_minutes=ref.get(nid),
            get_cdn=(lambda nid=nid: rawstore.cached("cdn/boxscore", nid, lambda: cdn_nba.boxscore(nid))) if nid else None,
            espn_aliases=aliases)
        summ = res["summary"]
        g = tables.game_record(summ, srow, nid, season)
        if res["cdn"] is not None and g["n_ot"] is None:
            g["n_ot"] = max(0, int(res["cdn"].get("period", 4)) - 4)
        games.append(g)
        for r in res["rows"]:
            if not r.get("espn_player_id"):
                if r["did_not_play"]:
                    continue  # id-less DNP placeholder; a real miss is caught by the gate
                r["espn_player_id"] = f"nba:{r['nba_player_id']}"
            pgs.append({"game_id": eid, **r})
        totals = {}
        if summ:
            totals.update({t: v for t, v in tables.team_totals_espn(summ).items() if res["team_source"].get(t) == "espn"})
        if res["cdn"] is not None:
            totals.update({t: v for t, v in tables.team_totals_cdn(res["cdn"]).items() if res["team_source"].get(t) == "cdn"})
        tgs += [{**r, "source": res["team_source"].get(r["team"], r["source"])} for r in tables.team_game_rows(g, totals, "espn")]
        core = lambda eid=eid: (rawstore.load("espn/core_odds", eid) or {"payload": []})["payload"]
        ln = espn.pregame_line(eid, summ or {"pickcenter": []}, get_core=core)
        if ln:
            src = "espn/summary" if ln and ln["source"] == "espn_pickcenter" else "espn/core_odds"
            rec = tables.line_record(g, ln, (rawstore.load(src, eid) or {}).get("fetched_at_utc"))
            if rec:
                lines.append(rec)
        dqs += [{**d, "season": season} for d in res["dq"]]
        if (i + 1) % 300 == 0:
            log.info("%s built %d/%d games", season, i + 1, len(sched))

    games_df = pd.DataFrame(games)
    bad_venue = games_df[~games_df["venue_id"].isin(VENUES)]
    if len(bad_venue):
        raise ValueError(f"unknown venues: {bad_venue[['game_id', 'home']].to_dict('records')[:5]}")
    pg = pd.DataFrame(pgs)
    pg["nba_player_id"] = pg["nba_player_id"].astype("Int64")
    out = {
        "games": games_df,
        "player_games": pg.drop(columns=["jersey"]),
        "team_games": pd.DataFrame(tgs),
        "game_lines": pd.DataFrame(lines),
        "team_context": tables.team_context(games_df),
        "data_quality": pd.DataFrame(dqs, columns=["dq_id", "season", "nba_game_id", "espn_game_id", "team",
                                                   "nba_player_id", "check", "detail", "status", "resolution",
                                                   "attempts", "last_checked_utc"]),
    }
    # stats.nba.com advanced logs: stored for research only (never model features, parity rule 7)
    adv = _nba("nba_api/playergamelogs_advanced", season)
    if len(adv):
        out["research_player_adv"] = adv
    tadv = _nba("nba_api/teamgamelogs_advanced", season)
    if len(tadv):
        out["research_team_adv"] = tadv
    return out


def players_table(nba_to_espn: dict[int, str]) -> pd.DataFrame:
    rows, missing = [], []
    for pid, eid in nba_to_espn.items():
        rec = rawstore.load("espn/athlete", str(eid))
        if rec:
            rows.append({"nba_player_id": pid, **tables.player_bio(rec["payload"])})
        else:
            missing.append(pid)
    if missing:
        log.warning("no ESPN athlete record for %d crosswalk players (rerun backfill_download --stages bio)",
                    len(missing))
    return pd.DataFrame(rows)


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--seasons", default="2025-26")
    args = ap.parse_args()
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")
    px = pd.read_csv(REF / "player_xwalk.csv", dtype={"espn_player_id": str, "espn_alt_ids": str})
    nba_to_espn = dict(zip(px["nba_player_id"].astype(int), px["espn_player_id"]))
    aliases = {a: int(pid) for pid, alts in zip(px["nba_player_id"], px["espn_alt_ids"].fillna(""))
               for a in alts.split(";") if a}
    for season in args.seasons.split(","):
        out = build_season(season, nba_to_espn, aliases)
        d = OUT / season
        d.mkdir(parents=True, exist_ok=True)
        for name, df in out.items():
            df.to_parquet(d / f"{name}.parquet", index=False)
        log.info("%s: %s", season, {k: len(v) for k, v in out.items()})
    players_table(nba_to_espn).to_parquet(OUT / "players.parquet", index=False)


if __name__ == "__main__":
    main()
