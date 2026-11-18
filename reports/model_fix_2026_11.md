# Model fix research (2026-11-18)

Scripts: `research/model_fix_2026_11/` (build.py first; parquet caches gitignored). Data: every morning run 10/25-11/17
(replays 10/25-11/7, live 11/8-11/17), 65,062 offers (7 sportsbooks + PrizePicks), 13,671 props, box scores, closing lines.
Strategies are walk-forward: each test day (11/1-11/17, 16 days) uses parameters fitted on earlier days only.
"Close EV" = expected return of the bet at its own price if the consensus closing no-vig probability is the truth
(a far less noisy read of edge than wins and losses).

## Diagnosis

| finding | evidence |
|---|---|
| Projections (means) are fine | projection - consensus line +0.18 on average; MAE 3.95 vs the line's 3.87 |
| The simulation leans under | sim P(over) at book lines 44.5% vs 47.9% actual and 49.5% market; sim median 0.7-1.6 below the line |
| Cause of the lean | the PIT recal map fitted on 2025-26's last 60 game dates (incl. playoffs) = 1.4 pp; raw sim shape ~2 pp |
| Widening the sim (rate uncertainty) | barely matters: Brier 0.2518 -> 0.2513 at sd 0.25; not the fix |
| Unders beat the market a bit | unders beat the closing no-vig on 18 of 23 days, 1.7 pp on average (t ~2.3); combos strongest (PRA -4.3, P+R -3.7), 3PM the other way. Outside evidence is mixed |
| The sim has real information | its gap to the morning market predicts the line move to close (t = 26) |
| ... but it is over-weighted | best logit weight on the gap ~0.2; once the close is known almost nothing is left (0.08 +- 0.05) |
| Current rule loses to the close | 2,149 bets: +0.1% ROI, close EV -1.43%, positive close EV on 4 of 16 days; same-book same-line close EV -3.2% although 70% "beat the close" |

## Candidate rule (frozen in `research/model_fix_2026_11/frozen_rule.json`)

P(over) = expit(logit(consensus fair P at the offer's line) + c x (logit(sim P) - logit(consensus) - center[market])),
sim without the old recal map, center = the sim's average lean per market, c = 0.6 x the fitted weight (0.194 -> 0.117).
Bet when EV at the offer's own price >= 4%; best offer per prop; max 1 bet per player-game; never bet at Pinnacle.

| test days 11/1-11/17 | bets | /day | hit | units | ROI | close EV | + close EV days | unders |
|---|---|---|---|---|---|---|---|---|
| current live rule | 2,149 | 134 | 53.4% | +3.2 | +0.1% | -1.43% | 4 of 16 | 93% |
| candidate | 138 | 8.6 | 59.2% | +20.2 | +14.7% (se 8.1) | **+5.06%** | **15 of 16** | 53% |
| candidate, 11/1-11/7 | 76 | | 58.3% | +11.7 | +15.5% | +5.85% | | |
| candidate, 11/8-11/17 | 62 | | 60.3% | +8.5 | +13.7% | +4.31% | | |
| higher volume (0.75 x c, EV >= 3%) | 343 | 21 | 53.5% | +20.4 | +6.0% | +3.78% | | 49% |

Overs +7.5% ROI (65 bets), unders +21.0% (73). Same-book same-line close EV +3.46% (31 bets).
Every shrink (0.5-1.0) x threshold (3-5%) combination had positive close EV (+2.5% to +7.0%).

## Caveats
- 16 test days; the ROI is noisy (+-8%). The close EV is the solid part.
- The shrink 0.6 and the 4% threshold were picked looking at these test days (every nearby choice was also positive).
- M7 shadow (live days only): slightly more information than the champion (gap weight 0.12, t 2.0 vs 0.05, t 0.8); weak.

## Next
1. 11/20-21: grade 11/18-11/20 with the frozen rule (true out-of-sample).
2. If it holds and the user says go: sql/007 probability = the formula above (consensus fair P via v_prop_probs line
   shifts), EV threshold, 1 per player-game, no Pinnacle bets; drop the 2026-06 recal map; refit center and c weekly.
