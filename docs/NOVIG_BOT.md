# Novig exchange: collection + guarded bot (2026-12-21, user)

User: "if we start collecting novig odds thru the day can we create a bot that places bets ... calculate the fee to make
sure its still profitable and make any rules and guardrails for the bot."

Code: `nbaprops/novig.py`, `scripts/novig.py`, `sql/085_novig.sql`, tests `tests/test_novig.py` (incl. Novig's published
signing vectors). Runs at the end of every lines.yml run (hourly 7 AM-11 PM ET, :27/:47 10 AM-2 PM, 8-13 min before
each tip); never fails the lines run.

## Why it is separate from everything else
Novig was collected through PropLine on 10/29-30 and dropped (jumpy exchange prices, lopsided leftover orders). This time
it is read straight from Novig's **public catalog** (no key, no PropLine quota) into its own tables. Nothing Novig enters
prop_lines, the consensus, flags, the public record, posts or the site.

## Novig facts the code relies on (docs.novig.com, read 2026-12-21)
- Price = probability on a 279-step grid (0.001-0.050 by 0.001, 0.055-0.945 by 0.005, 0.950-0.999 by 0.001).
- 1 contract pays **1 cent**. Every order BUYS an outcome; the ask for OVER = 1 - best UNDER bid.
- Taker fee per contract = c x P x (1 - P), c from `market.fee.preGame.coefficient` (0.03 pre-game on NBA props; 0.06
  live). Makers pay nothing. As a share of stake: 3% x (1 - P) = 1.5% at even money. Every GOLIVE voids resting orders.
- `*_PROTECTED` markets = participation protection: if the player logs no 3rd-quarter / 4th-quarter / OT minutes (any
  reason, incl. a mid-game injury) it resolves at its pregame fair price. Regular markets settle like a sportsbook prop
  (void if he never plays; action once he plays). Since sql/086 the bot trades both (`protected_only` = false): ~5
  protected vs 70-100 regular sides cleared 4.5% EV per run on 12/21. The `protected` column splits the results.
- Paper exchange (api.paper.novig.com) = play money, its own market ids and a SIMULATED book, so paper fills say nothing
  about real liquidity. Hence the **shadow** mode below.
- Production needs KYC + a location check (no AZ / MI / NV, no VPN). No bot terms found in the API docs: check the ToS
  before production. An order is refused (451) unless the ACCOUNT's device passed a geolocation check in an allowed state
  within the last 3 days; the bot stops for the run on the first 451.
- The user lives in Connecticut: CT ordered Novig (and 8 others) to stop sports contracts to CT residents (Sept 2026). Real
  money only while the user is in an allowed state (they travel to NY and TX; both listed as available in Dec 2026, re-check
  Novig's state page before going live). Never a VPN.

## Pipeline (sql/085 + sql/086)
1. **Hourly (every lines.yml run)**: today's NBA player props, 8 markets x plain/protected (~9,800 markets incl. every alt
   strike). Players matched by normalized name to today's board (store_edges), start within 3 h of our tip. Sides buyable
   at 0.20-0.85 (protected first, time-boxed 90 s) priced with `public.novig_fair` -> `ops.bet_nba_fair` (the My Bets
   fair at any line: sportsbook consensus moved to Novig's strike with the player's simulation, + the v2 model shift =
   `model_p`; market-only = `fair`). The fair price + player gates are stored ON the market row (`fair_over`,
   `model_over`, `priced_at`, `p_play` ...). Sides with EV >= 0 after the fee -> `novig_evals`.
2. **Every 5 minutes, 10:00 ET until the last tip** (pg_cron `nbaprops-novig-fast` -> `ops.novig_tick`, pg_net, no
   Actions minutes): Novig's public catalog for today's props (4 requests; protected only if `protected_only`), prices refreshed on known markets,
   price changes -> `novig_quotes`, then the bot. Fair prices only change when sportsbook lines / projections change
   (hourly), so they are reused until 90 min old (`max_fair_age_min`).
3. **Bot = `public.novig_bot_decide` (one implementation, called by both)**, `novig_bot_config` (one row):
   - `env = 'shadow'` (default): picks bets under the guardrails on the REAL book; fill simulated at the top of the book
     only (best price, its size: conservative). Nothing is sent. This is the profitability test.
   - `env = 'paper'`: picks become `pending`; the hourly Python run sends them as IOC orders to Novig's paper exchange
     (needs `NOVIG_KEY_ID` / `NOVIG_PRIVATE_KEY` secrets). Plumbing test only.
   - `env = 'production'`: real money. **Only on the user's go**, after shadow beats the close; also needs the
     `NOVIG_ALLOW_PRODUCTION=yes` env var in lines.yml AND production keys. (A faster executor than hourly would be
     needed before production.) Orders are refused (451) without a recent device geolocation in an allowed state.
4. **Grade**: `public.novig_bot_grade()` from player_games (DNP = void), then the closing Novig price and the closing
   sportsbook fair at the strike -> `clv`. Results: `v_novig_bot` / `python -m scripts.novig report`.
5. **Nightly cleanup** (pg_cron `nbaprops-novig-cleanup` 09:40 UTC -> `ops.novig_cleanup`): before yesterday, evals
   collapse to the best-EV row per (day, market, side); markets never +EV and never bet are deleted (quotes cascade);
   kept markets keep only closing quotes; after 45 days only markets the bot bet remain; fetch log 3 days, run log 30 days.
   Bot orders are kept forever.

## Guardrails (defaults in sql/085 + 086; change with an UPDATE on novig_bot_config)
| Rule | Default |
|---|---|
| Kill switch | `enabled` (true = shadow runs; false = collect + price only) |
| One bet per player per day | any market, side or strike (`player_done`); an unfilled attempt is not a bet |
| Bets per day | `max_bets_per_day` 40 |
| Players per game | `max_bets_per_game` 4 |
| Sizing | quarter Kelly (`kelly_frac` 0.25) at the fee-inclusive price, capped at 1% of bankroll per bet |
| Bankroll | `bankroll` ($1,000) + every graded P&L of that env |
| Daily risk | total cost of today's orders <= 20% of bankroll (shadow sizing; reset before real money) |
| Per game | <= 4% of bankroll |
| Open risk | ungraded orders <= 30% of bankroll |
| Edge | EV >= 4.5% after the taker fee with the v2 probability, and EV >= 0 with the market-only fair |
| Stale / news | skip if market fair - (ask + fee) > 8 pp; fair price older than 90 min is not used |
| Market quality | 3+ sportsbooks on the prop; ask 0.30-0.75 (about +233 to -300) |
| Player | P(play) >= 0.9, not low confidence, not on the injury report (any status but Available) |
| Timing | pre-game only, 15+ min before tip; IOC orders only (nothing rests into GOLIVE) |
| Per run | max 15 orders |
| Price | limit = highest grid price still clearing the EV bar; never a market order |
| Secrets | keys only in GitHub secrets / .env; trading key can't withdraw (Novig scope rule) |

## Setup for paper (optional, plumbing test)
1. Sign up at paper.novig.com -> "Fill in KYC Data, Accept all Terms, and Start with $10,000".
2. Profile -> Settings -> Novig API -> Create Key: save the `.pem` as `data/novig/paper-mgmt.pem` (gitignored), note the key ID.
3. `python -m scripts.novig setup --mgmt-key-id <ID> --mgmt-pem data/novig/paper-mgmt.pem --fund 1000 --set-secrets`
   (opens a bot subaccount with its own trading key and sets the GitHub secrets; nothing printed).
4. `UPDATE novig_bot_config SET env = 'paper';` (back to shadow any time).

## Review (~2 weeks of shadow, ~early January)
Fill rate and size at our EV bar, realized ROI after fees, CLV vs the sportsbook close, protected vs plain liquidity,
and whether maker (post-only) orders would beat taker after adverse selection. Production only on the user's go.
