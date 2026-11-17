-- 041: Threads + Instagram through Buffer (user 2026-11-16). content_posts gets platform 'threads' (a copy of every X
-- post) next to 'instagram' (daily carousel, Monday carousel, Stories; slides in content_posts.card). Both are created
-- by scripts/content.py + nbaprops/content/buffer.py; the Content page still shows Reddit and X only.
-- Run once in the Supabase SQL editor.
alter table public.content_posts drop constraint if exists content_posts_platform_check;
alter table public.content_posts add constraint content_posts_platform_check
  check (platform in ('reddit', 'x', 'instagram', 'threads'));
