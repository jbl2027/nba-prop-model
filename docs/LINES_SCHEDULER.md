# Lines scheduler in Supabase (pg_cron + pg_net + Vault)

GitHub's own cron skipped most `lines.yml` runs on 2026-10-19/20, so Supabase dispatches the collector:
`sql/011_lines_scheduler.sql` runs `ops.lines_tick()` every 5 min (:02, :07, ... :57). Between 7:00 AM and
11:00 PM ET it calls GitHub's "run workflow" API for lines.yml on main when

- it is a **:07 slot** (hourly since sql/024; :07 and :37 before 2026-10-29; once per slot) and a game is still to tip today (or today's schedule is not known yet), or
- a game **tips in 8-13 min** (once per tip time; games tipping together share one dispatch).

Today's tips come from the ESPN scoreboard, fetched by pg_net from 9:30 AM ET at most every 30 min. No games -> no
dispatches. GitHub's lines.yml cron (hourly at :07) stays on as the backup; the collector skips a game snapshotted
< 10 min ago, so overlapping runs spend no PropLine quota (each still costs ~1 Actions minute). Exception: a game that
has crossed into its last 15 min (the pre-tip run) or its closing window (30 min) since that snapshot is always taken.

## 1. GitHub fine-grained token (this repo only)

1. GitHub -> avatar -> **Settings** -> **Developer settings** -> **Personal access tokens** -> **Fine-grained tokens**
   -> **Generate new token**.
2. Name `supabase-lines-scheduler`. Expiration: 1 year (calendar reminder to rotate, step 6).
3. Resource owner `jbl2027`; **Repository access -> Only select repositories -> `nba-prop-model`**.
4. **Repository permissions -> Actions: Read and write.** Everything else "No access" (Metadata read-only is added
   automatically and is required).
5. Generate and copy it (`github_pat_...`; shown once). Never put it in the repo, `.env`, a saved query or a chat.

It can start/cancel workflows and read run logs in this repository only: no code, secrets or settings.

## 2. Put the token in Vault

Supabase dashboard -> **Project Settings -> Vault** (or **Integrations -> Vault**) -> **Add new secret**:
name `github_lines_pat`, secret = the token, description `GitHub PAT: nba-prop-model Actions read/write`.
(The UI keeps the token out of the SQL editor's query history. SQL alternative, in a new unsaved query:
`select vault.create_secret('github_pat_...', 'github_lines_pat', 'GitHub PAT: nba-prop-model Actions');`)

## 3. Run the SQL

SQL editor -> paste all of `sql/011_lines_scheduler.sql` -> **Run**. It enables pg_cron and pg_net (if the editor
refuses, enable both under **Database -> Extensions** first and run it again), creates schema `ops` (not exposed to
the API; anon/authenticated have no access) and schedules the job `nbaprops-lines-dispatch`. Re-running it is safe.

## 4. Check it is firing

After the next :07 (7 AM - 11 PM ET, game day):

```sql
select * from ops.lines_dispatch_status order by dispatched_utc desc limit 20;   -- status_code 204 = run queued
select jobid, status, return_message, start_time from cron.job_run_details
 where jobid = (select jobid from cron.job where jobname = 'nbaprops-lines-dispatch')
 order by start_time desc limit 10;                                                 -- every 5 min, 'succeeded'
select * from ops.lines_schedule where et_date = (now() at time zone 'America/New_York')::date;  -- today's tips
```

and in GitHub Actions a `lines` run with event `workflow_dispatch` a minute later. `401` = token wrong/expired,
`404` = token lacks access to the repo or the workflow path changed, null = no answer yet (pg_net is asynchronous).

## 5. Pause / resume

```sql
select cron.unschedule('nbaprops-lines-dispatch');                     -- pause
select cron.schedule('nbaprops-lines-dispatch', '2,7,12,17,22,27,32,37,42,47,52,57 * * * *', 'select ops.lines_tick()');
select ops.lines_tick(now(), true);                                      -- dry run: what would dispatch now
```

## 6. Rotate the token

New token (step 1), then Vault -> `github_lines_pat` -> edit, or
`select vault.update_secret((select id from vault.secrets where name = 'github_lines_pat'), 'github_pat_...');`
Then revoke the old token in GitHub.
