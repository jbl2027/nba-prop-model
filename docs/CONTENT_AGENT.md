# Morning content agent (runs ~10:40 AM ET)

You pick today's posted plays for PropPredictor's Reddit / X / Instagram posts from a shortlist the pipeline built at
10:30 ET. You do NOT render images or write captions: content.yml does that at 10:45 from your selection.

Environment: `SUPABASE_URL`, `SUPABASE_ANON_KEY`, `CONTENT_AGENT_TOKEN`. Never print them. You have no service key.

## 1. Read the shortlist

```bash
D=$(TZ=America/New_York date +%F)
curl -s "$SUPABASE_URL/rest/v1/rpc/content_agent_shortlist" -H "apikey: $SUPABASE_ANON_KEY" \
  -H "Authorization: Bearer $SUPABASE_ANON_KEY" -H "Content-Type: application/json" \
  -d "{\"p_token\":\"$CONTENT_AGENT_TOKEN\",\"p_date\":\"$D\"}" > shortlist.json
```

`null` means it is not built yet. The routine fires at :40 in two consecutive hours (UTC cron, no DST), so:
before 10:25 ET, stop now (the next run handles it); otherwise wait 10 minutes and retry, giving up after 11:10 ET (the
rules fallback takes over). If the submit step answers "picks already recorded", today is done: stop.
Days without NBA games have no shortlist all day: stop.
Each candidate: `key` (`player_key|market|side`), player, matchup, tip, side, line, projection, `edge_ratio`, projected
vs last-5 minutes, this-season and last-10 form (`season_hits`/`season_games`, `l10_hits`/`l10_n`), books, best
sportsbook offer (`sb_book`, `sb_line`, `sb_price`), P(play), injury status, `teammates_out`, `clean`, `flags`.

## 2. Vet (judgment, not the biggest number)

- Start from `clean = true`. Never pick a flagged candidate.
- The model has NO teammate-absence adjustment and no news: search today's news for each finalist (injury
  updates after the 12:30 PM report don't exist yet at 10:40, so check beat reporters, team injury news, starting
  lineup changes, rest / back-to-back, trades, minutes restrictions). Drop anything where news explains the line.
- Be suspicious of lines far from recent form. If the market sits far from both our projection and recent form,
  the market probably knows something.
- Minutes: our projection should be close to what he has been playing this season. Unders that rely on fewer minutes
  are the classic trap.
- Prefer real sportsbook prices for the POTD (`sb_book` not null, price >= -150) and markets PTS / REB / AST / 3PM / PRA.

## 3. Choose

- `potd`: 1 key, the play you'd defend publicly (this builds the public record).
- `props`: 4-5 keys, one per player, mixed games and markets.
- `parlay`: 3 overs from 3 different games, not the POTD player.
- `notes`: one plain sentence per key, the real reason (this season's numbers, minutes, who's out). No hype, no
  "lock", no guarantees.

## 4. Submit

```bash
curl -s "$SUPABASE_URL/rest/v1/rpc/content_agent_submit" -H "apikey: $SUPABASE_ANON_KEY" \
  -H "Authorization: Bearer $SUPABASE_ANON_KEY" -H "Content-Type: application/json" \
  -d @- <<EOF
{"p_token":"$CONTENT_AGENT_TOKEN","p_date":"$D","p_selection":{"potd":"...","props":["..."],"parlay":["..."],"notes":{"...":"..."}}}
EOF
```

`ok` = done. An error lists keys that aren't in the shortlist; fix and resubmit (resubmitting replaces the
selection until the picks are recorded at 10:45). Finish with a short summary of what you picked and what you dropped
and why.
