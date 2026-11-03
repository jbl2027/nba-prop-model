"""Where the daily pipeline reads and writes: Supabase (live) or a local parquet directory (dry runs/replays).

LocalStore writes everything locally. Reads merge the local rows with the fallback store's rows
(local wins on the table key), so a replay sees the full Supabase history plus what it wrote itself,
and never writes to Supabase.
"""
from __future__ import annotations

import json
from pathlib import Path

import pandas as pd

from nbaprops import db

KEYS = {
    "games": "game_id", "player_games": "game_id,espn_player_id", "team_games": "game_id,team",
    "team_context": "game_id,team", "game_lines": "game_id,source,fetched_at_utc", "data_quality": "dq_id",
    "players": "nba_player_id", "espn_bios": "espn_player_id", "pipeline_runs": "run_id",
    "rosters": "snapshot_date,team,espn_player_id", "injury_reports": "report_ts,game_date,team,player_name",
    "projections": "run_id,game_id,player_key", "grades": "run_id,game_id,player_key",
    "baseline_preds": "game_id,player_key,method",
    "prop_lines": "game_id,book,market,propline_player_id,line,fetched_at", "prop_events": "game_id",
    "prop_alt_lines": "game_id,book,market,propline_player_id,kind,line,fetched_at",
    "prop_players": "propline_player_id",
    "prop_api_usage": "usage_date", "prop_runs": "run_id", "prop_snapshots": "run_id,game_id",
    "prop_prunes": "week,started_utc",
    "projection_dists": "run_id,game_id,player_key", "sim_recal": "asof_date", "dist_grades": "run_id,game_id,player_key",
    "monitor_daily": "game_date,model_version,mode,metric,segment,level,stat", "model_alerts": "alert_key",
    "challenger_status": "challenger,asof_date",
}
# tables written only by the pipeline: a LocalStore never reads these from the fallback
PIPELINE_TABLES = {"pipeline_runs", "rosters", "injury_reports", "espn_bios", "projections", "grades",
                   "baseline_preds", "prop_lines", "prop_alt_lines", "prop_players", "prop_events", "prop_api_usage", "prop_runs",
                   "prop_snapshots", "prop_prunes", "projection_dists", "sim_recal", "dist_grades", "monitor_daily",
                   "model_alerts", "challenger_status"}


def _apply(df: pd.DataFrame, filters: dict[str, str] | None) -> pd.DataFrame:
    """Subset of PostgREST filter syntax for local frames: eq. neq. in.() gte. gt. lte. lt. is.null."""
    for col, f in (filters or {}).items():
        if col not in df:
            return df.iloc[:0]
        op, _, val = f.partition(".")
        s = df[col].astype(str)
        if op == "eq":
            df = df[s == val]
        elif op == "neq":
            df = df[s != val]
        elif op == "in":
            df = df[s.isin(val.strip("()").split(","))]
        elif op == "is" and val == "null":
            df = df[df[col].isna()]
        elif op == "is" and val in ("true", "false"):
            df = df[df[col].fillna(val == "false").astype(bool) == (val == "true")]
        elif op in ("gte", "gt", "lte", "lt"):
            df = df[getattr(s, {"gte": "ge", "gt": "gt", "lte": "le", "lt": "lt"}[op])(val)]
        else:
            raise ValueError(f"unsupported filter {col}={f}")
    return df


class SupabaseStore:
    name = "supabase"

    def read(self, table: str, columns: str = "*", filters: dict[str, str] | None = None) -> pd.DataFrame:
        return db.select(table, columns, filters, order=KEYS.get(table))

    def upsert(self, table: str, df: pd.DataFrame) -> int:
        return db.upsert(table, df, KEYS[table]) if len(df) else 0

    def insert(self, table: str, df: pd.DataFrame) -> int:
        """Insert-only: existing keys are kept as they are."""
        return db.insert_ignore(table, df, KEYS[table]) if len(df) else 0

    def delete(self, table: str, filters: dict[str, str]) -> int:
        return db.delete(table, filters)


class LocalStore:
    name = "local"

    def __init__(self, root: Path, fallback: SupabaseStore | None = None):
        self.root, self.fallback = Path(root), fallback
        self.root.mkdir(parents=True, exist_ok=True)

    def _path(self, table: str) -> Path:
        return self.root / f"{table}.parquet"

    def read(self, table: str, columns: str = "*", filters: dict[str, str] | None = None) -> pd.DataFrame:
        frames = []
        if self.fallback is not None and table not in PIPELINE_TABLES:
            frames.append(self.fallback.read(table, columns, filters))
        if self._path(table).exists():
            loc = _apply(pd.read_parquet(self._path(table)), filters)
            if columns != "*":
                loc = loc[[c for c in columns.split(",") if c in loc]]
            frames.append(loc)
        frames = [f for f in frames if len(f)]
        if not frames:
            return pd.DataFrame()
        out = pd.concat(frames, ignore_index=True)
        key = [k for k in KEYS.get(table, "").split(",") if k in out]
        return out.drop_duplicates(key, keep="last") if key else out

    def delete(self, table: str, filters: dict[str, str]) -> int:
        if not filters:
            raise ValueError("refusing to delete without filters")
        p = self._path(table)
        if not p.exists():
            return 0
        df = pd.read_parquet(p)
        gone = _apply(df, filters).index
        df.drop(index=gone).to_parquet(p, index=False)
        return len(gone)

    def insert(self, table: str, df: pd.DataFrame) -> int:
        """Insert-only: rows whose key exists locally are dropped (the stored row wins)."""
        if not len(df):
            return 0
        p = self._path(table)
        out = pd.concat([pd.read_parquet(p), df], ignore_index=True) if p.exists() else df.copy()
        out.drop_duplicates(KEYS[table].split(","), keep="first").to_parquet(p, index=False)
        return len(df)

    def upsert(self, table: str, df: pd.DataFrame) -> int:
        if not len(df):
            return 0
        p = self._path(table)
        new = df.copy()
        for c in new.columns:      # parquet needs one type per column (e.g. dicts -> JSON text)
            if new[c].map(lambda v: isinstance(v, (dict, list))).any():
                new[c] = new[c].map(lambda v: json.dumps(v, default=str) if isinstance(v, (dict, list)) else v)
        out = pd.concat([pd.read_parquet(p), new], ignore_index=True) if p.exists() else new
        out = out.drop_duplicates(KEYS[table].split(","), keep="last")
        out.to_parquet(p, index=False)
        return len(df)
