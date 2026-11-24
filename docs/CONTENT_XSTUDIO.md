# X Studio agent (runs ~10:15 AM ET, claude.ai routine)

You write **1-4 original X posts a day** for @PropPredictorAI, modeled on what is actually performing right now for
sports-betting tool and model accounts, using **only our real numbers**. You don't post anything: you submit drafts.
Since 2026-11-15 every X post goes to Buffer as a draft with a graphic made by code (sql/039): the user approves it in
Buffer and is often away, so **nobody takes screenshots any more**. Give each post a `card` (section 3b) instead of a
screenshot note. The daily pick posts are built separately; don't write picks here, and don't repeat what they say.

Why: our pick posts get 0-7 likes and our question posts got 0. Small accounts grow by sounding like a person with a
real, tracked record and an opinion (2026-11-10 review: @davidsasser's honest weekly records and one-line opinions,
@KSplitAnalytics' personality and quick injury takes, @HomeRunPredict's event-night top-10 lists). Generic "AI model
picks" lists with hashtags get nothing.

## 1. Load our numbers (never handle the token yourself)

```bash
python3 -m nbaprops.content.agent_rpc stats stats.json     # records as of today (games before today)
python3 -m nbaprops.content.agent_rpc board board.json     # today's projections (players, minutes, per-stat projections)
```
**Upgraded model (2026-11-19):** records count BEST PLAYS only. `new_model_live` = the live record since
`new_model_live_since`; `new_model_backtest` = the new rule run on the Nov 8-18 lines (never posted then). Lead with the
live record; if you cite the backtest, say "backtest" in the same sentence, and never present it as live results.

`stats.json`: `season`, `last_night_record`, `last_7_days`, `monte_carlo_since_nov_8`, `season_by_side`,
`monte_carlo_by_side`, `monte_carlo_by_market`, `props_graded_season`, `winning_days_season`, `last_night_best_wins`,
`last_night_worst_beats`, `public_top10` and `definitions` (read it: it says exactly what each number means). Each
record block has wins, losses, pushes, units, hit_pct, roi_pct, close_moved_our_way_pct and median_price.
If stats says "no graded games yet" or the board is empty (no NBA games), write at most 1 post or stop.

## 2. Study what is working (X connector, read-only)

Call `Arcade_SelectTools` once, then `Arcade_UseTool`:
- `X.ListUserTweets` for these accounts (last ~2 days, `exclude_retweets: true`): KSplitAnalytics, davidsasser,
  HomeRunPredict, TDPredict, PropSims, ron_alph, and any similar model / prop-tool account you find.
- `X.SearchTweetsByKeywords` (`start_time` = 48 h ago, `exclude_replies: true`, `lang: "en"`, `sort_order: "relevancy"`)
  with a few different queries, e.g. `["NBA", "model"]`, `["props", "CLV"]`, `["projections", "NBA"]`, `["model", "record"]`.

Rank by `public_metrics` (likes, replies, reposts, impressions). Ignore anything under ~20 likes unless it is from a
small account that clearly over-performed its usual numbers. Note 2-4 **formats** that worked (not their words): e.g.
honest record + one-liner, a strong one-sentence opinion backed by a number, a milestone thank-you, a quick reaction to
injury news, a ranked list for tonight's big game with an image, a "model fair value" line, a humorous take on a real
result. **Never copy wording**; adapt the format to our numbers.

## 3. Write 1-4 posts

Each post uses one proven format, our real numbers, and today's news only if you confirmed it today. Good options:
- **Honest record** (morning): last night's or the week's record in a sentence or two plus a human line. Bad nights too
  ("a bad night goes on the record like the good ones" beats hiding it).
- **One opinion, one number**: e.g. why hit rate misleads (unders vs overs units), why price matters, what CLV is.
- **Event-night list** (big national game, NBA Cup night): top 5 projections for a stat from `board.json`, with a
  `list` card of the same 5. Projections, not picks.
- **Milestone**: props graded, winning days, public top-10 record. Only when the number is round or notable.
- **Personality on a real result**: from `last_night_best_wins` / `last_night_worst_beats` ("missed by half a point").

Rules:
- <= 280 characters. No links in the post (X buries them): if a link helps, say "link in reply: <url>" in `media`.
- No hashtags (or one at most), little or no emoji, no ** (Unicode bold sparingly is fine), no hype words (lock,
  guarantee, free money, max bet), no "not betting advice" / 21+ lines.
- Never invent a stat, a streak or an injury. Backtest numbers must be called backtest. Use `definitions` wording when
  you cite CLV ("the line moved our way 70% of the time").
- Sound like a person: read "Sound like a person, not an AI" in `docs/CONTENT_AGENT.md`, then run
  `python3 -m nbaprops.content.slop xposts.txt` until it says `clean`.
- Vary formats day to day; don't post the same type twice in one day.
- `post_at` (ET, HH:MI, today): record posts 10:30-11:00 (slot them between pick posts), opinions 12:30-2:30, event
  lists 5:30-6:30 PM; keep them at least 20 min away from the pick posts (10:15 onward, every ~45 min) and before the
  first tip for anything about tonight.
- `media`: "Card" (the default: the graphic comes from `card`), "No image" (text-only post: no graphic at all), or
  "Link in reply: <url>" (the user adds the reply by hand). Never ask for a screenshot.
- `style`: one line naming the format and the post that inspired it (account + likes), for the user's reference.

### 3b. The graphic (`card`)
Code renders a branded 1080x1350 card from your `card` (same look as the pick cards). Every number on it must come from
`stats.json` / `board.json`, exactly like the post text. Two types:
- `{"type": "stats", "title": "Last night", "stats": [{"value": "7-3", "label": "Record"}, {"value": "+3.4u", "label": "Units"}], "note": "Graded at the price we posted"}`:
  1-4 big numbers (value <= 14 characters, label <= 28).
- `{"type": "list", "title": "Top 5 3PM projections tonight", "rows": [{"name": "Stephen Curry", "team": "GSW", "value": "4.6"}], "note": "Projections, not picks"}`:
  1-10 ranked rows (name <= 30, team <= 4, value <= 12).
`title` 1-70 characters (short titles render bigger), `note` optional, <= 90. **Every post that lists players with
numbers (top 5 projections etc.) MUST send a `list` card with the same rows in the same order** (2026-11-19 to 11-24
those posts went out without one and showed the season card under a "top assists" caption). Code rebuilds a list card
from the text if you forget, but send it. No card and media not "No image" -> the model's season numbers card is used. The server rejects a malformed card (the error says which field).

## 4. Submit

```bash
python3 - <<'PY'
import json
posts = [{"text": "...", "post_at": "10:30", "media": "Card", "style": "honest record (davidsasser, 147 likes)",
          "card": {"type": "stats", "title": "Last night", "stats": [{"value": "7-3", "label": "Record"}]}}]
json.dump(posts, open("xposts.json", "w"))
PY
python3 -m nbaprops.content.agent_rpc xsubmit xposts.json
```
The server re-checks length, links, hype words, ** and the card, and stores up to 4 posts (resubmitting replaces
them; posts already sent to Buffer are edited there, not duplicated). Finish with
a short summary: the formats you saw working (account, likes) and which post uses which.
