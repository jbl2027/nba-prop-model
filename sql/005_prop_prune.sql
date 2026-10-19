-- Weekly prune of prop_lines price-only ticks (archive to Storage first). Run once after 004. Idempotent.

-- What each stored row is, set by the collector at insert time (scripts/lines.py):
--   opening     first stored row of its (game, book, market, player) key
--   line        the line moved (this line was not in the key's previous stored snapshot)
--   suspension  same line, suspension flag flipped
--   price       same line, same suspension, only prices changed   <- the only kind ever pruned
--   unchanged   closing snapshot row identical to the previous state (is_closing = true)
-- Rows with change_kind null (stored before this column existed) are never pruned.
alter table prop_lines add column if not exists change_kind text;

-- One row per prune of an ISO week (ET game dates); a week pruned again later (catch-up) gets another row.
create table if not exists prop_prunes (
  week           text not null,              -- e.g. 2026-W43
  file_path      text not null,              -- archive/prop_lines_archive/2026-W43.parquet (bucket/path)
  games          int not null,
  rows_archived  int not null,               -- rows read from prop_lines and added to the file this run
  rows_in_file   int not null,               -- rows in the uploaded file (re-downloaded and counted; a
                                             -- re-pruned week's file keeps the earlier rows too)
  rows_deleted   int not null,
  status         text not null,              -- ok | verify_failed | delete_mismatch
  started_utc    timestamptz not null,
  finished_utc   timestamptz,
  detail         text,
  primary key (week, started_utc)
);
alter table prop_prunes enable row level security;
revoke all on prop_prunes from anon, authenticated;

-- Private Storage bucket for the archives (service key only).
insert into storage.buckets (id, name, public) values ('archive', 'archive', false)
on conflict (id) do nothing;
