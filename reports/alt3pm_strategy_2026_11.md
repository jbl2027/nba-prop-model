# Alt 3PM strategy research (2026-11-19)

Scripts: `research/alt3pm_2026_11/` (build.py -> prep.py -> diag.py, strat.py, patterns.py, cand.py; parquet caches
gitignored). Data: morning runs 10/30-11/17 (replays to 11/7, live from 11/8), 6,240 player-rungs, 25,780 sportsbook
alt offers (DK, FD, BetMGM, Fanatics, BetRivers, Hard Rock), P(play) >= 0.9, not low confidence, box-score graded.
"Main fair" = the morning sportsbook consensus no-vig at the main 3PM line, carried to rung k by a logit shift of the
sim's curve (only the sim's shape is used, not its level). Close EV = the bet price against the CLOSING main fair.

## Live paper tracking (sql/036, 11/11-11/17)
166 graded plays: 29 wins, -45.0u, -27.1% ROI; hit 17.5% vs sim 25.2%; price moved our way 82%.
But alt prices shorten into the close ~62-65% of the time for every offer (no model), so most of that CLV is drift.

## Findings
| finding | evidence |
|---|---|
| The sim adds no information beyond the main-line market | sim-gap logit weight 0.15, t 1.0; hit by sim-gap quartile flat |
| The live rule picks the sim's mistakes | live plays: sim 24.4%, main fair 21.3%, hit 16.6% |
| Main fair is the best predictor | log loss 0.434 vs sim 0.438 vs alt market 0.439 |
| Longshots are overpriced | best price, every offer: 5+ -17%, 6+ -57%, 7+ -48%; +1200 and up -37% / -52% by half |
| Alt prices out of line with the main market are value | below |

## Candidate rule (R1): alt price better than the main-line market says, at most +600
Bet the best book per player-rung when main fair x decimal - 1 >= 0 and price <= +600. No sim level, no tuning
beyond the +600 cut (longshots lost in both halves).

| | bets | /day | hit | fair | units | ROI | se | close EV | + days | moved our way |
|---|---|---|---|---|---|---|---|---|---|---|
| every offer at best price | 6,240 | 347 | 34.4% | 34.3% | -741.8 | -11.9% | 2.6 | -9.8% | 8/18 | 62% |
| R1 (no price cap) | 420 | 23 | 37.4% | 31.2% | +116.4 | +27.7% | 11.7 | +5.5% | 13/18 | 82% |
| **R1, <= +600** | 268 | 15 | 49.6% | 43.2% | +52.6 | +19.6% | 9.6 | +3.0% | 12/18 | 80% |
| R1 <= +600, 10/30-11/8 | 104 | | 34.6% | 31.4% | +14.8 | +14.2% | 18.1 | +1.1% | 4/9 | 70% |
| R1 <= +600, 11/9-11/17 | 164 | | 59.1% | 50.6% | +37.8 | +23.1% | 10.9 | +4.3% | 8/9 | 86% |
| R1 <= +600, one rung per player | 216 | 12 | 49.1% | 42.7% | +45.6 | +21.1% | 11.1 | +2.9% | 12/18 | 77% |

Positive in both halves and at every rung 1-5. Most plays are FanDuel (127; +37.6%). Of the live tracker's 166 plays
only 15 pass R1 (+1.2u); the other 151 lost 46.2u.

## Caveats
- 18 slates. ROI t ~2; close EV +3% is the steadier number, and it depends on the sim's shape for rungs away from the main line.
- Same-player rungs are correlated (43 of 216 player-games had 2+ rungs).
- The +600 cap was chosen after looking at both halves.

## Next (user's go)
Track R1 live next to the current rule in sql/036 (new rule column; main fair computed in SQL from prop_lines at
log time), then judge both at the ~12/2 check-in.
