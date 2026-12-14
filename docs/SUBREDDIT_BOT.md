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
1. **Run `sql/082_subreddit_bot.sql`** in the Supabase SQL editor.
2. **Log in to Devvit:** `cd reddit-bot && npx devvit login` (opens the browser; log in as the account that moderates r/PropPredictor).
3. **Upload the app:** `npx devvit upload`.
   - The first upload creates the app. If the name `proppredictorbot` is taken, change `name` in devvit.json.
   - The upload asks Reddit to approve the HTTP domain `banxpoucbkhedslkzyca.supabase.co`. Until it's approved, the bot's queue calls fail; check with `npx devvit logs PropPredictor`.
4. **Set the two secret settings:**
   - `npx devvit settings set botToken`: the value is SUBREDDIT_BOT_TOKEN from .env.
   - `npx devvit settings set anonKey`: the value is the Supabase anon key.
5. **Install the app:** `npx devvit install PropPredictor`.
   - Uploaded (unpublished) apps can only be installed on subs with under 200 members.
   - If r/PropPredictor is bigger, run `npx devvit publish` (unlisted) and wait for Reddit's review.
6. **Make u/proppredictorbot a moderator** with Posts permission, so it can sticky the Daily Highlights.
   - Optional: add post flairs named like `subreddit.FLAIR`. The app retries without flair if Reddit refuses it.
7. **Test:**
   - `python -m scripts.subreddit build --kind discussion`, then in r/PropPredictor's mod menu "PropPredictor bot: post what's due now".
   - Check the queue with `python -m scripts.subreddit queue`.

**Local preview, without storing or posting anything:** `python -m scripts.subreddit preview --kind rankings|pieces|roles|cbb_games|discussion|daily [--date D]` writes `data/subreddit/<date>/`.
