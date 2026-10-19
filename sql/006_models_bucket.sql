-- Model artifacts (Milestone 6 minutes model; later Milestone 7/8 models). Run once before promoting M6.
-- Private Storage bucket, service key only: models/<name>/<version>/... and models/<name>/champion.json
-- (nbaprops/artifacts.py; the last 3 champions are kept for rollback).
insert into storage.buckets (id, name, public) values ('models', 'models', false)
on conflict (id) do nothing;
