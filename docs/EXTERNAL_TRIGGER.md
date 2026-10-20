# External trigger for lines.yml (cron-job.org)

GitHub's own cron skipped most `lines.yml` runs on 2026-10-19/20. The primary trigger is the home-PC task
(`scripts/trigger_lines.py`, installed by `scripts/install_lines_trigger.ps1`), which only works while the PC is on.
This is the PC-independent option: cron-job.org (free) calls GitHub's "run workflow" API on a schedule.
Overlapping triggers are harmless: the collector skips a game snapshotted < 10 min ago (unless it has just
entered its closing window), so the PropLine quota is not spent twice.

## 1. Fine-grained personal access token (this repo only)

1. GitHub → avatar → **Settings** → **Developer settings** → **Personal access tokens** → **Fine-grained tokens**
   → **Generate new token**.
2. Name `cron-job-lines-trigger`. Expiration: 1 year (put a calendar reminder to rotate it).
3. Resource owner: `jbl2027`. **Repository access → Only select repositories → `nba-prop-model`**.
4. **Repository permissions → Actions: Read and write.** Leave everything else at "No access" (Metadata: read-only
   is added automatically and is required).
5. Generate and copy the token (`github_pat_...`). It is shown once. Do not put it in the repo, `.env` or chat.

What it can do: start, re-run or cancel workflows and read run logs in this one repository. It cannot read or change
code, secrets or settings.

## 2. cron-job.org job

1. Sign up at https://cron-job.org (free) → **Settings**: time zone **America/New_York**.
2. **Create cronjob**:
   - Title: `nba lines collect`
   - URL: `https://api.github.com/repos/jbl2027/nba-prop-model/actions/workflows/lines.yml/dispatches`
   - Schedule: **Custom** → minutes `3,33`, hours `10-22`, every day, every month. (The 10:33 PM run exits at once
     with no PropLine call once every game has tipped. October-June only: disable the job in the off-season.)
3. **Advanced** tab:
   - Request method: **POST**
   - Headers:
     - `Authorization: Bearer github_pat_...` (the token)
     - `Accept: application/vnd.github+json`
     - `X-GitHub-Api-Version: 2022-11-28`
     - `Content-Type: application/json`
   - Request body: `{"ref":"main","inputs":{"task":"collect"}}`
   - Treat as success: HTTP **204** (GitHub returns 204 No Content on a dispatch).
   - Notifications: on failure (e.g. 401 after the token expires).
4. Save, then **Test run**: expect 204, and a new `lines` run with event `workflow_dispatch` in the Actions tab.

The pre-tip snapshot (~10 min before each tip) depends on the day's schedule and stays on the home-PC task; this
job covers the regular :03/:33 runs, which already land in each game's final 30 min for :00/:30 tips.

## Optional: the daily pipeline too

A second job with the same token and headers, URL `.../actions/workflows/daily.yml/dispatches`, body
`{"ref":"main","inputs":{"mode":"auto"}}`, schedule minutes `20`, every hour. `--mode auto` runs only what is due
and not yet done, so extra runs finish in seconds.

## Revoking

GitHub → Settings → Developer settings → Fine-grained tokens → the token → **Revoke**. Then delete the cron-job.org job.
