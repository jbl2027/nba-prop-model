-- sql/057 (2026-11-21, user): tool launch week. One r/PropPredictor post a day (11/22-11/27) walking through a member
-- tool, stored in content_posts slot 'launch' (scripts/launch_week.py) and shown on the Content page. Reddit only for now:
-- the X / Threads posts wait for the launch videos (no Buffer). Same table, same "posted" checkboxes. Re-runnable.
alter table public.content_posts drop constraint if exists content_posts_slot_check;
alter table public.content_posts add constraint content_posts_slot_check
  check (slot in ('picks', 'results', 'sheet', 'studio', 'ncaab', 'launch'));
