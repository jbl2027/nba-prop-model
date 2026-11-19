-- 046: the public Buffer bucket `content-x` (sql/039) also takes MP4 (Instagram Reel of the daily picks, reel.py,
-- 2026-11-18, user). Reels are ~2-8 MB; limit 50 MB. Re-running is safe.
update storage.buckets
set allowed_mime_types = array['image/png', 'video/mp4'],
    file_size_limit = 52428800
where id = 'content-x';
