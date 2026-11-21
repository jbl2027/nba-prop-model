# Parlays, PrizePicks entries and profit boosts (2026-11-20)

Scripts: `research/parlay_2026_11/` (build.py -> corr.py, evaluate.py, books.py; parquet caches gitignored).
Data: 223 games 10/21-11/19, 13,931 props with a two-sided sportsbook closing line + box score; our 154 v2 picks
11/8-11/19 (57 PrizePicks, 97 sportsbook; 11/8-11/18 = backtest, 11/19 live). PrizePicks payouts = PropLine's standard
published table (Power 2/3/4/5/6 = 3/5/10/20/37.5x; Flex 3 = 2.25/1.25, 4 = 5/1.5, 5 = 10/2/0.4, 6 = 25/2/0.4;
varies by state and promo). Growth = Kelly-optimal expected log bankroll growth, exact enumeration over outcomes.

## 1. How correlated are legs? (closing consensus as the expectation; residual correlation of hit/miss)
| relationship | pairs | corr | P(both overs) vs independent |
|---|---|---|---|
| opponents, any stats | 219k | -0.006 | 0.99x |
| teammates, any stats | 190k | -0.001 | 1.00x |
| teammates, points & points | 10k | -0.043 | 0.96x |
| teammates, assists & points | 16k | +0.038 | 1.04x |
| same player, points & PRA | 2.5k | +0.715 | 1.71x |
| same player, threes & points | 2.7k | +0.517 | 1.53x |
Cross-player correlation is close to zero; only same-player legs are strongly correlated (books price those in SGPs).
Closing consensus is calibrated (quintiles within ~1-4 pp), so it is used as the leg truth below.

## 2. PrizePicks: entry type matters more than anything else
EV per entry, all legs at true win chance p (independent):
| p | Power 2 | Power 3 | Power 4 | Power 5 | Power 6 | Flex 3 | Flex 4 | Flex 5 | Flex 6 |
|---|---|---|---|---|---|---|---|---|---|
| 54.3% | -11.5% | -19.9% | -13.1% | -5.6% | -3.9% | -13.4% | -12.6% | +0.3% | +0.9% |
| 56% | -5.9% | -12.2% | -1.7% | +10.1% | +15.7% | -8.7% | -4.5% | +11.9% | +17.6% |
| 57% | -2.5% | -7.4% | +5.6% | +20.3% | +28.6% | -5.9% | +0.6% | +19.3% | +28.5% |
Our PrizePicks picks: consensus at flag 56.3%, at close 57.3%, hit 58.7% (46 decided).
- 2- and 3-pick entries (Power or Flex) LOSE money even with our picks: the payout is too low.
- 5- and 6-pick Flex are the only structures near the -119 the record assumes, and they are +EV at 55%+ legs.
- Bankroll growth, one day with 6 picks at 57%: every 5-of-6 Flex (6 entries) 57 bp/day > one 5-pick Flex 40 >
  one 6-pick Flex 25 > one 6-pick Power 10; 2/3-pick plans 0 (never bet). Flex beats Power at equal EV (less variance).
- Correlation: two teammates' points overs cost ~3 pts of EV on a 6-Flex; teammate assists + points add ~3. Small.
- Realized 11/8-11/19 (every combo of each day's picks): Flex 5 +15.2%, others noisy (46 picks; not evidence).

## 3. Sportsbooks: straights beat parlays without a boost
4 cross-game legs at p 0.54 / -110 (+3.1% each), one book:
| plan | EV per $ | Kelly stake | growth |
|---|---|---|---|
| 4 straights | +3.1% | 13.6% | 21.0 bp |
| 6 x 2-leg round robin | +6.3% | 6.1% | 18.7 bp |
| 2 x 2-leg | +6.3% | 4.7% | 14.7 bp |
| 1 x 4-leg | +12.9% | 1.1% | 6.6 bp |
| straights + 4-leg | +5.1% | 13.4% | 21.0 bp |
Parlay EV % compounds, but growth (what a bankroll actually earns) is lower. And a parlay sits at ONE book:
| book | prop hold | best price share | EV lost vs best book |
|---|---|---|---|
| FanDuel | 6.1% | 32% | 2.4% |
| DraftKings | 6.6% | 28% | 2.9% |
| Hard Rock | 6.7% | 13% | 2.8% |
| Fanatics | 7.1% | 20% | 3.2% |
| BetMGM | 7.1% | 26% | 3.6% |
| BetRivers | 7.6% | 19% | 3.9% |
Forcing a leg onto one book costs ~2.4-3.9% EV, about our whole edge (+3-4%). Our flags at one book in different games
on the same day: 2+ legs on 26 of 48 book-days, 3+ on 4, 5+ never. Same-game parlays of different players add the
book's SGP margin with no correlation to gain (section 1); same-player SGPs are priced by the book (no data on SGP
prices: PropLine's SGP pricer is a paid tier).

## 4. Profit boosts (EV per $1; legs at -110)
| boost | 1 leg fair | 1 leg ours | 2 fair | 2 ours | 3 fair | 3 ours | 4 fair | 4 ours | 5 fair | 5 ours |
|---|---|---|---|---|---|---|---|---|---|---|
| none | -4.5 | +3.1 | -8.9 | +6.3 | -13.0 | +9.6 | -17.0 | +12.9 | -20.8 | +16.4 |
| 25% | +6.8 | +15.4 | +7.6 | +25.6 | +5.6 | +33.0 | +2.2 | +39.1 | -1.7 | +44.4 |
| 50% | +18.2 | +27.6 | +24.2 | +44.8 | +24.2 | +56.5 | +21.4 | +65.2 | +17.3 | +72.4 |
Break-even boost for no-edge legs at -110: 1 leg 10%, 2 legs 13.4%, 3 legs 17.5%, 4 legs 22.1%, 5 legs 27.3%
(at -120: 20 / 27 / 36 / 46 / 57%). A boost adds about boost x (1 - win chance) per $, so longer parlays get more of it.
- Sizing: quarter Kelly for a 25% boosted 3-leg of our legs = 1.1% of bankroll (2 legs 1.9%, 4 legs 0.6%); most boosts
  cap the stake below that, so bet the max eligible stake when EV > 0.
- Max payout caps can flip it: 5-leg 50% boost, $50 at a $1,000 cap = -$4 EV (uncapped +$36).

## Answer
Yes, but only in two situations:
1. PrizePicks: always 5- or 6-pick Flex (or several 5-pick Flex entries across 6 picks), never 2- or 3-pick entries.
   This is math on published payouts plus leg probabilities our closing-line data supports (56-57%).
2. Sportsbook profit boosts: a boosted parlay beats the same bets straight whenever the boost exceeds the break-even
   above (about 13-22% for 2-4 fair legs) and the cap allows it; with our +EV legs it is +EV at any boost.
Otherwise straight bets: unboosted parlays grow a bankroll slower, give up line shopping (~3% per leg), and cross-player
correlation is too small to exploit. Same-game parlays: no evidence they help; not testable without SGP prices.

## 5. PrizePicks optimizer backtest (`pp_build.py`, `pp_bt.py`; every PrizePicks main offer at morning flag time 11/8-11/19)
5,631 graded offers. p = v2 edge-tier probability of our side (model + sportsbook market), fair = sportsbook consensus at
PrizePicks' line. Break-even per leg on a 5/6-pick Flex ~54.25%.
| legs | n | players/day | mean p | hit | se |
|---|---|---|---|---|---|
| all offers p 50-54% | 5,191 | | 0.516 | 0.516 | |
| p 54-55% | 268 | | 0.544 | 0.582 | |
| **p >= 55%** | 172 | 12.5 | 0.561 | **0.605** | 0.037 |
| p >= 55% and books fair > 54.3% (user's idea) | 84 | 6.8 | 0.565 | 0.595 | 0.054 |
| books fair >= 55% only (no model) | 61 | 4.9 | 0.564 | 0.590 | 0.063 |
| current flags (EV >= 3%) | 55 | 4.6 | 0.574 | 0.636 | 0.065 |
- p >= 55% gives 11+ players on 11 of 12 days (enough for 6-pick entries); the extra books filter halves the pool with no
  better hit rate (p already includes the market). p looks conservative (hit > p in every bucket above 54%).
- Entries (one set a day from the top legs): 11 days is far too few to judge entries (day se 25-40%). Every-5-of-6 Flex
  +44% (66 entries), single 6-Flex -24%, Power 5/6 never cashed (expected ~1 cash in 11 days). Leg hit rate is the evidence.
- Built: Tools -> PrizePicks Optimizer (frontend `src/lib/pp.ts`): legs p >= 55% (v_edges model_p, PrizePicks rows), skip
  injury-tagged / P(play) < 0.9 / low confidence, one per player, no teammates' points overs, 2+ teams; Flex 5/6, Power 5/6 and
  every-5-of-6 compared by EV and quarter-Kelly stake; payouts editable (state differences).
