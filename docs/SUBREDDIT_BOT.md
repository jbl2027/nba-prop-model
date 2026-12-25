# r/PropPredictor bot: content plan and setup

User, 2026-12-14: build the bot, post good consistent content to r/PropPredictor:
- One daily highlight post combining the NBA and college picks.
- Write-ups and graphics, no records.
- Weekly content people enjoy.
- The r/sportsbook NBA / CBB posts stay as they are; the user keeps posting those by hand.

## How it works

1. Python builds the posts during runs that already happen (no new Actions minutes):
   - The builders are in `nbaprops/content/subreddit.py`; the graphics come from `sub_cards.py`, in the X Studio look.
   - Posts are written to `sub_posts` (sql/082) with a `post_at` time.
2. The Devvit app in `reddit-bot/` runs on Reddit. Every 15 minutes it:
   - calls `sub_bot_queue` (token-checked, returns at most 2 posts per tick);
   - uploads each graphic to Reddit (`media.upload`);
   - submits a rich-text post with flair, and stickies the Daily Highlights;
   - reports back with `sub_bot_done`.
   Posts go out as the app's own account (u/proppredictorbot).
3. Queue rules:
   - A failed post retries up to 3 times.
   - A post more than 6 hours late is skipped, so no pick card goes out after tip.
   - A post the bot already took is never rebuilt.

| Run (content.yml) | Builds |
|---|---|
| results (~8:15 ET) | Mon rankings, Sat best college games, Sun discussion, and the college-only Daily Highlights on days with no NBA slate |
| picks (~10:15-12:00 ET) | Daily Highlights, then Tue/Thu/Sat alt-line outliers and Wed/Fri minutes watch |
| ncaab / ncaab-night | the college part of that day's Daily Highlights (`cbb_part`, never posted on its own) |

## Weekly plan

**Every day: Daily Highlights.** Posted after the picks run (from 10:30 ET) and stickied.
- **Content:** the posted NBA props, each with its card and write-up; the alt-line parlay, if no leg has started; and the college plays (card + write-ups).
- **Close:** a question and one site link.
- **Why it works:** a single predictable daily thread is what a small sub rallies around, and comments build there.

**Monday: College Power Rankings.**
- **Content:**
  - a top-25 table card (W-L, net rating, 7-day move);
  - a biggest-movers card for the top 100;
  - a short write-up on #1, the best offense and the best defense.
- **Why it works:** rankings posts are the most argued-about format in college hoops. "Who's too high?" gets comments.

**Tuesday, Thursday, Saturday: Alt-Line Outliers** (Parlay Pieces).
- **Content:** the morning's biggest +EV alternate lines, with a card plus a line per pick showing main line, implied % vs ours, and EV.
- **Filters:**
  - at least 2 books;
  - price -400 to +250;
  - EV of 5% or more;
  - one pick per player, at most 2 per stat;
  - tip at least 1 hour away.
- **Why it works:** it teaches something (why alt ladders are softer) and has a concrete, checkable number.

**Wednesday, Friday: Minutes Watch.**
- **Content:**
  - players projected for 5+ more minutes than their season average tonight;
  - teammates on the injury report who explain the jump;
  - projected vs season points.
- **Why it works:** it's useful to prop, DFS and fantasy readers, it isn't a pick, and it starts "who else gets a bump?" threads.

**Saturday: Today's Best College Games.**
- **Content:** up to 6 games between top-100 teams, chosen for good matchups and close spreads, with our projected score and win chance.
- **Why it works:** it gives people a viewing guide plus an upset prompt.

**Sunday: Weekly Discussion.** Text only. It has prompts and lists the week's post schedule, so people know what's coming.

### Guardrails (in the code)
- **No records** in any r/PropPredictor post.
  - None of our own W-L, units, ROI or hit rate.
  - `subreddit.clean()` drops any sentence that looks like one, and any hype word (`captions.BANNED`), from agent write-ups.
  - Team W-L in the rankings is fine.
- **Every number comes from our tables.** No invented stats; the write-ups are templates filled with data.
- **One site link per post,** at the end. Each post ends with a real question.
- **Images are 1080x1350,** with the "Model numbers, not a guarantee / 21+" footer on the card. No 21+ line in the text.

### Ideas for later (not built)
- **NBA schedule week ahead:** 4-game weeks and back-to-backs (needs future schedule rows).
- **Monthly "how the model works"** explainer.
- **Polls,** via a Devvit custom post.
- **Post performance:** read engagement back through the app.

## Setup (one time)
**Live since 2026-12-25: BUNDLE mode.** Each content.yml results / picks run runs `python -m scripts.subreddit bundle`
(queued posts due from 6 h ago to 24 h ahead, graphics as data URLs) into `reddit-bot/src/queue.json`, then
`devvit upload` + `devvit install PropPredictor` with secret DEVVIT_AUTH_TOKEN (the contents of `~/.devvit/token`;
the CLI refreshes it). The app's 15-minute scheduler posts each due post once (Redis key `posted:<id>`). sub_posts rows
stay 'queued' (the app can't report back); the links are in `npx devvit logs PropPredictor`. Before switching to PUSH
(below), mark the already-posted rows posted so they don't go out twice. Known issue 2026-12-25: Reddit's media service
failed every image upload on @devvit 0.15.8 (internal parse error); upgraded to 0.15.9.

Since 2026-12-22 the bot works by PUSH. Reddit refused the Devvit fetch allowlist for both supabase.co and
theproppredictor.com (Reddit never approves personal domains), so the app makes no outbound requests. Supabase pg_cron
`nbaprops-sub-bot-push` (sql/087, every 5 min) sends each due post to the app's external endpoint with a managed
token. The card images travel as data URLs in `sub_posts.images`, filled by `subreddit.queue`.
1. **Done:** `sql/082` + the app v0.0.4 (external endpoint `/external/post`) uploaded and installed on r/PropPredictor
   (Devvit login u/No-Pressure-1044).
2. **External-endpoints access:** a limited-access feature, requested through Reddit's form (linked from the Devvit docs,
   capabilities/server/external-endpoints). Wait for the grant.
3. **Run `sql/087_sub_bot_push.sql`** in the Supabase SQL editor.
4. **Managed token:** https://developers.reddit.com/apps/proppredictorbot/developer-settings -> create an App Token. Copy
   the `devvit_at_...` secret; Reddit shows it only once.
5. **Subreddit id:** open https://www.reddit.com/r/PropPredictor/about.json in a browser and copy `"name": "t5_..."`.
6. **Vault** (SQL editor):
   `select vault.create_secret('<devvit_at_...>', 'devvit_app_token');`
   `select vault.create_secret('https://proppredictorbot-<t5_...>-external.devvit.net/external/post', 'devvit_bot_url');`
   (If the Developer Settings page shows the endpoint URL, use that one.)
7. **Make u/proppredictorbot a moderator** with Posts permission, so it can sticky the Daily Highlights.
8. **Test:** `select ops.sub_bot_push_tick();` then check `select id, kind, status, error, reddit_url from sub_posts
   order by post_at desc limit 5;`. Logs: `cd reddit-bot && npx devvit logs PropPredictor`.
   To send a post right away: `update sub_posts set post_at = now() where id = <id>;`.

The old pull path (`sub_bot_queue` / `sub_bot_done`, the site relay `/api/sub-bot`) is no longer called by the app.

**Local preview, without storing or posting anything:** `python -m scripts.subreddit preview --kind rankings|pieces|roles|cbb_games|discussion|daily [--date D]` writes `data/subreddit/<date>/`.
