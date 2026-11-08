# M8 go-live check: projection edges (C) vs Monte Carlo probability edges (D)
Morning-run replays 2026-10-20 to 2026-11-06 (16 slates), knowable-then data only. C = live model (M4 + M5 + M6); D = C + simulation. Same projections in both (max difference 0.0000), so only the edge rule differs. 3,787 player-games; 3,537 distributions.

Graded at each flagged prop's best offer (line and price at flag time, 1 unit; PrizePicks at -119), pushes excluded from the hit rate. CLV = that book's closing line or no-vig price moved our way.

## Flagged edges

| rule | flagged props | W-L (hit %) | units (ROI) | beat the close | median price |
|---|---|---|---|---|---|
| C projection edge (live today) | 3,663 | 2023-1630-10 (55.4%) | -8.4u (-0.2%) | 72.3% of 2,620 | -119 |
| D probability edge (M8) | 5,790 | 3171-2619 (54.8%) | +159.8u (+2.8%) | 71.3% of 4,687 | -114 |

## Public list (top 10 a day: 1-4x, P(play) >= 0.9, not low confidence)

| rule | props | W-L (hit %) | units (ROI) | beat the close | median price |
|---|---|---|---|---|---|
| C | 120 | 61-59 (50.8%) | -15.0u (-12.5%) | 84.4% of 90 | -131 |
| D | 120 | 64-56 (53.3%) | +1.4u (+1.1%) | 82.8% of 99 | -112 |

## Overlap

Flagged by both (same side): 2,503; C only: 1,160; D only: 3,287.

| subset | props | W-L (hit %) | units (ROI) | beat the close | median price |
|---|---|---|---|---|---|
| both | 2,503 | 1394-1109 (55.7%) | +70.5u (+2.8%) | 73.5% of 2,014 | -115 |
| C only (dropped by M8) | 1,160 | 613-543-4 (53.0%) | -81.9u (-7.1%) | 62.9% of 778 | -125 |
| D only (new with M8) | 3,287 | 1777-1510 (54.1%) | +89.4u (+2.7%) | 69.6% of 2,673 | -112 |

## Per market, flagged edges

| market | C | D |
|---|---|---|
| PTS | 247-243-1 (50.4%), -28.0u (-5.7%) | 433-398 (52.1%), -6.4u (-0.8%) |
| REB | 282-192-2 (59.5%), +20.1u (+4.2%) | 454-358 (55.9%), +31.2u (+3.8%) |
| AST | 303-228-4 (57.1%), -4.2u (-0.8%) | 362-304 (54.4%), +15.5u (+2.3%) |
| FG3M | 259-198 (56.7%), -30.0u (-6.6%) | 321-263 (55.0%), +4.1u (+0.7%) |
| PRA | 262-212 (55.3%), +17.3u (+3.6%) | 433-356 (54.9%), +28.9u (+3.7%) |
| PR | 230-215 (51.7%), -14.8u (-3.3%) | 418-351 (54.4%), +18.4u (+2.4%) |
| PA | 218-170 (56.2%), +19.3u (+5.0%) | 361-275 (56.8%), +44.5u (+7.0%) |
| RA | 222-172-3 (56.3%), +12.0u (+3.0%) | 389-314 (55.3%), +23.5u (+3.3%) |

## Per day, flagged edges (units)

| date | C | D |
|---|---|---|
| 2026-10-20 | +0.0 (0) | +0.0 (0) |
| 2026-10-21 | +0.0 (0) | +0.0 (0) |
| 2026-10-22 | +0.0 (0) | +0.0 (0) |
| 2026-10-23 | +0.0 (0) | +0.0 (0) |
| 2026-10-25 | -10.1 (253) | +18.1 (418) |
| 2026-10-26 | +1.8 (347) | +3.5 (565) |
| 2026-10-27 | -18.6 (189) | -15.0 (268) |
| 2026-10-28 | +14.7 (454) | +42.0 (700) |
| 2026-10-29 | +17.6 (116) | +26.7 (148) |
| 2026-10-30 | -15.2 (439) | -24.6 (690) |
| 2026-10-31 | +33.8 (230) | +96.4 (444) |
| 2026-11-01 | -9.5 (121) | -3.3 (246) |
| 2026-11-02 | +41.4 (574) | +76.0 (839) |
| 2026-11-04 | -5.5 (536) | +2.9 (811) |
| 2026-11-05 | -4.7 (59) | -3.5 (147) |
| 2026-11-06 | -54.0 (345) | -59.1 (514) |

## Calibration of D's probabilities (every offer, one per prop, sportsbooks)

| | props | model Brier | market (no-vig) Brier | model better |
|---|---|---|---|---|
| all | 8,022 | 0.2510 | 0.2480 | no |
| AST | 887 | 0.2517 | 0.2454 | no |
| FG3M | 952 | 0.2455 | 0.2454 | no |
| PA | 882 | 0.2507 | 0.2500 | no |
| PR | 1,103 | 0.2546 | 0.2510 | no |
| PRA | 1,009 | 0.2504 | 0.2502 | no |
| PTS | 1,176 | 0.2549 | 0.2496 | no |
| RA | 892 | 0.2533 | 0.2474 | no |
| REB | 1,121 | 0.2461 | 0.2446 | no |

Reliability (model's probability of the side it leans, vs how often that side won):

| model P(side) | props | avg model P | actual hit rate |
|---|---|---|---|
| (0.0, 0.3] | 2 | 28.2% | 0.0% |
| (0.3, 0.4] | 39 | 37.8% | 35.9% |
| (0.4, 0.45] | 146 | 43.1% | 40.4% |
| (0.45, 0.5] | 682 | 48.1% | 44.6% |
| (0.5, 0.55] | 2,031 | 52.6% | 51.2% |
| (0.55, 0.6] | 2,061 | 57.4% | 52.5% |
| (0.6, 0.7] | 2,473 | 64.1% | 55.9% |
| (0.7, 1.0] | 588 | 74.4% | 61.9% |

## Follow-up: shrink the model's probability toward the market (scratch analysis, 2026-11-07)

D's raw probabilities are overconfident (64% claimed -> 56% hit). Blend = w x model + (1 - w) x the book's no-vig
probability, w fitted on 10/25-10/31 by Brier (w = 0.4), tested on 11/1-11/6:

| test week 11/1-11/6 | Brier | flagged | W-L (hit %) | units (ROI) | beat the close |
|---|---|---|---|---|---|
| market no-vig | 0.2486 | | | | |
| raw D (5 pp) | 0.2529 | 2,557 | 1367-1190 (53.5%) | +12.9u (+0.5%) | 69.5% |
| blend w 0.4 (5 pp) | **0.2483** | 830 | 449-381 (54.1%) | +17.8u (+2.1%) | **75.5%** |
| blend w 0.4 (2 pp) | | 2,498 | 1340-1158 (53.6%) | +22.3u (+0.9%) | 69.5% |

Blend reliability on the test week: 52.5% claimed -> 50.4%, 57.0% -> 53.4%, 62.4% -> 66.0% (well calibrated). The
blend is the only version at least as good as the market's own probabilities. Small sample (12 slates, w fitted on 6).

## Through the real edge SQL (2026-10-25 to 2026-11-06, Edge Results page method: best offer, morning)

| rule (through sql/007 + 015) | props | W-L (hit %) | units (ROI) | beat the close | median price |
|---|---|---|---|---|---|
| C projection edges (live today) | 3,668 | 2026-1633 (55.4%) | -17.7u (-0.5%) | 70.3% | -120 |
| D M8 blended probability edges | 2,171 | 1221-950 (56.2%) | +124.1u (+5.7%) | 76.9% | -114 |

Per day (units, props):

| date | C | D |
|---|---|---|
| 2026-10-25 | -11.4 (253) | +15.4 (186) |
| 2026-10-26 | +2.7 (347) | -1.3 (206) |
| 2026-10-27 | -19.2 (189) | -18.5 (132) |
| 2026-10-28 | +13.1 (455) | +49.1 (342) |
| 2026-10-29 | +17.4 (116) | +5.2 (39) |
| 2026-10-30 | -17.1 (439) | +13.0 (250) |
| 2026-10-31 | +33.5 (230) | +49.5 (155) |
| 2026-11-01 | -10.9 (122) | -4.6 (86) |
| 2026-11-02 | +40.6 (577) | +37.3 (309) |
| 2026-11-04 | -7.6 (536) | +1.4 (272) |
| 2026-11-05 | -4.8 (59) | -0.6 (44) |
| 2026-11-06 | -54.0 (345) | -21.7 (150) |
