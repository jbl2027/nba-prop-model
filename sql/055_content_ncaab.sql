-- sql/055 (2026-11-21, user): college basketball (NCAAM) marketing posts get their own content slot 'ncaab'
-- (scripts/content.py ncaab: X / Threads / Instagram card through Buffer + the Reddit daily-thread comment on the
-- Content page). Same table, same "posted" checkboxes. Re-runnable.
alter table public.content_posts drop constraint if exists content_posts_slot_check;
alter table public.content_posts add constraint content_posts_slot_check
  check (slot in ('picks', 'results', 'sheet', 'studio', 'ncaab'));
