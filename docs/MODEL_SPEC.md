# MODEL_SPEC Research Foundation: NBA Player Prop Projection Model (Free Data Only)

Build the model as **(probability of playing) × (minutes distribution) × (per-minute rates, each shrunk toward a prior with its own decay speed)**, and spend most of the engineering on minutes and teammate availability, because that is where the published evidence shows the gains are. Opponent "defense vs position" adds almost nothing, and points-level hot-hand effects are too small to model.

## TL;DR
- **Realistic accuracy targets are modest.** A public 2025-26 walk-forward backtest got gradient boosting to a points MAE of 4.47, against 4.70 for a season-average baseline (about 5% better). Rebounds went from 1.93 to 1.85, assists from 1.37 to 1.31, 3PM from 0.90 to 0.84, and minutes from 5.32 to 4.62 (about 13% better). The single most valuable feature group was teammate/lineup availability; opponent defence improved points MAE by only 0.009.\[1\]
- **Shrink and decay stat by stat.** Role stats (starting, minutes, playing at all) should forget in about 1–3 games. Shot mix and usage take about 13–17 games, rebounds and blocks about 40–55 games, and shooting percentages more than a season (DARKO's published half-lives). 3P% needs about 240 league-average attempts of padding (Medvedovsky); steal rate needs about 500 possessions (beta-binomial fits).
- **Simulate full distributions, not point estimates.** Use a negative-binomial / gamma-Poisson layer over a simulated minutes draw, with a shared game-level latent factor so combo props (PRA etc.) are correlated. Score everything on CRPS, pinball loss and interval coverage under strict walk-forward validation. Injury-status play probabilities have to be computed from the archived official NBA PDFs: there is no published NBA dataset of them.

---

## Evidence-strength legend
- **[WS] Well-supported:** multiple independent or quantitative sources.
- **[MS] Moderately supported:** one credible quantitative source, or practitioner consensus.
- **[SP] Speculative:** a reasoned default with no direct published support. Must be validated in the backtest before it is trusted.
- **[DATA GAP]:** needs data not available from nba_api / cdn.nba.com / official injury reports / hoopR.

---

## 1. Stat stabilization and regression to the mean

### Key findings
**The padding method is the right primitive.** Medvedovsky defines it as adding X league-average attempts to a player's year-to-date numerator and denominator. His example: Duncan Robinson's 17-of-34 start becomes (17 + 240×.355)/(34 + 240) = .373. The key property is that "the amount of padding remains constant throughout the season." He fit his padding values by differential evolution on every player after every game since 2001, roughly 750K rows, to predict rest-of-season performance.\[2\] His results:
- 3P% stabilizes at about **242 attempts**, far fewer than the **750** in Darryl Blackport's 2014 KR-21 analysis.\[2\]
- Plus-minus needs **over 1,000** league-average possessions.\[2\]
- Minutes are "extremely stable… almost entirely a coach's decision."\[2\]

[WS] Most of his per-stat table is published only as an image. The subagent confirmed no text copy exists, so the other values below come from a different source.

**Beta-binomial empirical-Bayes priors (tothemean, NBA data since 1996-97)** give a ready-made padding table.\[3\] The effective padding equals α+β, in the stat's own denominator units:

| Stat | α | β | Prior mean | Effective padding (α+β) | Denominator |
|---|---|---|---|---|---|
| 3P% | 73.2 | 137.3 | .348 | ~210 | 3PA |
| 2P% | 54.9 | 60.7 | .475 | ~116 | 2PA |
| FT% | 15.5 | 5.5 | .736 | ~21 | FTA |
| AST% | 2.1 | 13.8 | 13.5% | ~16 | assist opportunities |
| BLK% | 0.7 | 20.7 | 3.1% | ~21 | opp 2PA |
| DRB% | 6.0 | 35.4 | 14.5% | ~41 | DRB opportunities |
| ORB% | 2.0 | 33.0 | 5.7% | ~35 | ORB opportunities |
| STL% | 8.4 | 508.0 | 1.6% | ~516 | possessions |
| TOV% | 13.3 | 83.6 | 13.8% | ~97 | possessions |
| USG% | 12.0 | 52.2 | 18.7% | ~64 | possessions |
| FTr | 2.8 | 6.7 | .292 | ~9.5 | FGA |
| 3PAr | 0.5 | 1.9 | .214 | ~2.4 | FGA |

How to read this: a small α+β relative to typical volume means the stat is quickly "owned" by the player. That covers 3PA rate, FT rate, AST%, rebound rates and BLK%. A large value means slow stabilization: STL% (~516 possessions, about 5–6 full games of a starter's possessions) and 3P% (~210–240 attempts).

**Caveat:** these priors use a single league-wide mean. For FT% the small α+β (~21) reflects large real between-player spread around a single mean. Once you use a player-specific or position-specific prior mean, the effective padding gets *larger*. DARKO's FT% half-life of 1.4 seasons points the same way. [MS]

**DARKO's decay half-lives are the best public evidence on "fast vs slow."** They are in games, for a 31-year-old, and DARKO adjusts them for age:\[4\]

| Stat | Half-life |
|---|---|
| Starting | ~1 game |
| Minutes | ~2 games |
| Playing at all | ~3 games |
| 3PA share | ~13 games |
| Usage | ~17 games |
| Assist rate | ~24 games |
| Points | ~31 games |
| Blocks | ~41 games |
| Defensive rebounds | ~46 games |
| Offensive rebound rate | ~54 games |
| Steal rate | ~75 games |
| Turnovers | ~1.1 seasons |
| FT% | ~1.4 seasons |
| 3P% | ~1.5 seasons |

DARKO weights each past game by β^t, with t in days and a separate β per stat fitted by differential evolution. It combines that with a modified Kalman filter, merges the two with a GBDT, and adjusts for rest, travel, home court, opponent, age, seasonality and team changes. [WS]\[4\]

**Team changers:** DARKO "gets less confident in its understanding of a player's talent when they change teams, effectively increasing its 'learning rate'." [MS]\[4\]

**Rookies:** DARKO seeds rookies from age, draft slot and height only, with no NCAA data, "and then DARKO learns about him as he plays, fastest at the start." [MS]\[4\]

**Between seasons:** "DARKO pulls its projections back toward average." [WS]\[4\]

**Team-level stats (for opponent and pace features) stabilize fast for style and slowly for outcomes.** Narsu (Nylon Calculus) measured the games needed for R² > 0.5 with full-season values:\[5\]

| Fast | Medium | Slow |
|---|---|---|
| Pace 4 | TOV% 10 | Opp FTR 14 |
| 3PAr 4 | ORB% 11 | DRB% 15 |
| FTR 5 | | FT% 16 |
| AST% 6 | | 3P% 26 |
| | | Opp 3P% 33 |

[WS]

### Recommendations (Section 1)
1. **Rate shrinkage formula.** For every per-opportunity rate r:
   `r_hat = (Σ w_g·x_g + k_s·r_prior) / (Σ w_g·n_g + k_s)`
   - w_g = 0.5^(games_ago / h_s) is the decay weight.
   - x_g and n_g are successes and opportunities in game g.
   - k_s is the padding.
   - r_prior is a hierarchical prior: last season's decayed player value blended with the position/archetype mean.
   - Starting values for k_s: 3P% 240 3PA; 2P% 115 2PA; FT% 60 FTA (raised from 21 because the prior is player-specific) [SP on the 60]; STL% 500 poss; TOV% 100 poss; USG% 65 poss; AST% 16 opps; DRB%/ORB% 40/35 opps; BLK% 21 opp 2PA; 3PA-rate 3 FGA (a 1–5 grid is fine).
   - Starting h_s values are DARKO's half-lives above.
   - Tune both k_s and h_s by walk-forward grid search on 2021-22/2022-23, then freeze them for the 2023-24+ backtest. [WS for the structure; MS for the exact values]
2. **Model components, not totals.** Project FGA2, FGA3, FTA, FG2%, FG3%, FT%, OREB, DREB, AST, STL, BLK and TOV separately, each per minute or per possession. Rebuild points as 2·FG2M + 3·FG3M + FTM. That keeps 3PM and points coherent inside the simulation. [WS, as in DARKO]
3. **Team changers.** For the first 15 games with a new team, halve every k_s and multiply h_s by 0.7 (a faster learning rate). Usage, AST% and rebound rates should also partly reset toward a role-based prior (Section 3). [SP magnitudes; MS direction]
4. **Rookies.** Prior = regression on draft pick, age and height (from the NBA.com draft/combine endpoints), fitted on 2010-2022 rookie first-20-game rates. Apply standard padding on top. [MS]
5. **Early season.** Carry the previous season's decayed estimate across the offseason with an additional 25% pull toward the population prior. Let the decay weights handle the rest; no special "games < N" rules. [SP on the 25%]

---

## 2. Minutes projection

### Key findings
- **Minutes are the hardest and most important input.** DARKO beat DFS sites "in every stat tested (minutes, points, rebounds, assists, blocks, turnovers, and threes made)" except minutes: "playing-time projections are the hardest part of any projection system." [WS]\[4\]
- **Role memory is very short:** starting halves in about 1 game, minutes in about 2, playing-at-all in about 3 (DARKO).\[4\] Recent rotation information dominates. [WS]
- **The biggest gain over naive baselines is in minutes.** In the public walk-forward backtest, GBM cut minutes MAE from 5.32 (season average) to 4.62. Adding lineup availability alone cut minutes MAE from 4.839 to 4.625.\[1\] [MS — one public GitHub project, all player-games]
- **Blowouts cost starters minutes, and the point spread forecasts them.** A grading study of 40,856 props found overs hit 46.7% in close games but only 40.9% in 20-point blowouts, "Minutes, purely," with the risk "hardest on the favorite's starters."\[6\] [MS, a practitioner dataset] A RotoGrinders heuristic cuts a minutes projection by 1.5% per point of spread above 7 (14-point spread → ×0.895).\[7\] [SP, a practitioner rule of thumb]
- **Return from injury:** formal restrictions are not published on the injury report. Coverage of recent returns describes typical ramps:
  - Tatum played 27 minutes in each of his first three games back, then 32.\[8\]
  - Bulls and Warriors stars were limited to roughly 24–30.\[9\]\[10\]
  - Banchero logged about 20–24.\[11\]
  - A star returning from Achilles was projected at 10–15 at first.\[12\]

  Teams also sometimes keep returning players out of back-to-backs.\[13\] [MS — anecdotal, consistent]
- **Back-to-backs** are a robust negative performance predictor (Cook, Charest, Walch & Bender, Chronobiology International 2022, 9,840 games from 2014–2018). [WS] Their effect on *minutes* specifically has no published magnitude. [SP]

### Recommendations (Section 2)
1. **Two-stage model.**
   - Stage A, `P(plays)`: an injury-status model (Section 3) plus a rest/DNP-CD classifier, with features for games since last DNP, team rest pattern and age×B2B.
   - Stage B, `minutes | plays`: a LightGBM regression with a quantile companion (τ = 0.1/0.5/0.9) or a predicted variance.
2. **Core minutes features**, all computed from games strictly before the target date:
   - Decayed minutes with half-lives of 2, 5 and 15 games.
   - Decayed start indicator (h = 1).
   - Minutes in the last 1 and 3 games.
   - Season minutes share of team minutes.
   - `team_vacated_minutes`: sum of decayed minutes of teammates ruled Out, plus expected missing minutes of Q/D players weighted by P(not play).
   - Positional vacancy, split guard/wing/big.
   - |spread|, signed spread, implied team total.
   - B2B flag, days rest, games in the last 7 days.
   - `games_since_return` (0, 1, 2, 3+) and `games_missed_before_return`.
   - Personal-foul rate (decayed).
   - Age.
   - Season month.
   - Team "tank" indicator (Section 4).
   - Days since trade/acquisition.
3. **Blowout handling inside the simulation, not as a fixed rule.**
   - Draw the final margin ~ Normal(−spread, σ≈12) [SP σ; calibrate on cdn.nba.com historical results vs spreads where available].
   - Apply an empirically fitted starter-minutes-loss curve f(|margin|) learned from 2021-23 box scores: regress minutes residual on the realized margin.
   - Use the 1.5%-per-point heuristic only as a sanity check.
4. **Return-from-injury prior.** For games_since_return ∈ {0, 1, 2}, cap the minutes median at min(pre-injury minutes, 24 + 3·games_since_return) when the player missed 10+ games. Learn the residual through the features. [SP; replace with the empirical ramp from your own data after the first backtest]
5. **Hard-reset rule for role changes.** If a player starts after not starting in the previous 10 games *and* a teammate in the same position group is Out, raise the minutes prior to the median minutes of that team's starters at that position over the last 15 games. [SP]

---

## 3. Teammate absence and usage redistribution

### Key findings
**Role vs skill (Neil Paine, Basketball-Reference, 1,866 role-changers since 1978).** The table compares the correlation of Year Y with the player's own Y-1 rate against the correlation with the Y-1 rate of the role he took over:\[14\]

| Stat | Own Y-1 | Role Y-1 |
|---|---|---|
| Usage% | **0.824** | 0.032 |
| Stl% | 0.793 | 0.303 |
| Tov% | 0.726 | 0.257 |
| Blk% | 0.912 | 0.457 |
| Ast% | 0.906 | **0.681** |
| OReb% | 0.933 | 0.648 |
| DReb% | 0.918 | 0.674 |
| TotReb% | 0.950 | **0.718** |

So usage, steals, turnovers and blocks are mostly *skill*: they travel with the player. Assist and rebound rates are heavily *role*-driven. [WS]\[14\]

**Rebounds are partly "stolen" from teammates (Birnbaum).** Each extra rebound by a center reduces his teammates' rebounds by about 0.61–0.69, so "about 2/3 of marginal rebounds are taken away from a teammate." For point guards the figure is 0.96.\[15\] When a big man sits, his rebounds flow mostly to the other bigs. [MS]

**Who is missing matters more than the opponent.** In the public backtest, adding lineup availability cut points MAE from 4.536 to 4.466, while opponent defence cut it by only 0.009.\[1\] [MS]

**Injury-status play rates: no published NBA dataset exists.** The subagent confirmed that NBA percentages online ("Probable 90–95%", "Questionable ~50%", "Doubtful <25%") are unsourced boilerplate or the league's nominal definitions. The only data-based benchmarks are NFL:
- Footballguys 2017-2023: Questionable players played 71% of the time, Doubtful 5.9%.\[16\]
- Probable players historically played about 95%.\[17\]

The official NBA injury report has been archived as PDFs since 2021-22. A public research repo shows they can be scraped by 15-minute slot from ak-static.cms.nba.com and parsed with pdfplumber, but it reported its URL pattern as "unverified until the first run."\[18\]\[19\] [WS that the data exists; DATA GAP for published rates]

### Recommendations (Section 3)
1. **Compute your own status → P(play) table** from the archived reports, using the last report ≥30 minutes before tip, matched to box scores. Stratify by status × (prior-10-game mpg ≥ 20 vs < 20) × injury type (rest/load management vs injury) × days since the status was first listed. Fit it as a logistic model refreshed each season.
   Until the table exists, use placeholder priors: Probable 0.93, Questionable 0.55, Doubtful 0.08, Out 0. [SP, borrowed loosely from NFL data; must be replaced]
2. **Simulate availability jointly.** In each Monte Carlo iteration, draw every Q/D/P player's availability first, then recompute teammates' minutes and rates conditional on that draw. Do *not* take the expected value of the absences, because redistribution is non-linear.
3. **Usage redistribution formula** [SP structure; MS direction]:
   - Vacated usage: `U_vac = Σ_out (usg_j × min_j)`.
   - Allocate to each active player i in proportion to `usg_i^α × min_i × pos_affinity(i, j)`, with α ≈ 1.5 as a starting value so high-usage players absorb disproportionately.
   - Cap each player's usage increase at +6 percentage points.
   - Expect efficiency to fall as usage rises (the "skill curve"): start at −0.5 TS points per +1 USG point. [SP, so validate]
4. **Assists:** treat AST% as role-driven. When the primary ball-handler (highest decayed AST%) is out, move 60% of his assist opportunities to the next-highest AST% active guard/wing. [SP]
5. **Rebounds:** when a big is out, give 2/3 of his rebound share to the remaining bigs and 1/3 to everyone else, in proportion to minutes, per Birnbaum. [MS]
6. **Learn residual corrections with features:**
   - `teammate_out_usage_sum`
   - `teammate_out_ast_share`
   - `teammate_out_reb_share`
   - `top_usage_teammate_out` (binary)
   - With/without features: the player's decayed stats in games where teammate X sat, for the top-2 usage teammates only, shrunk with a padding of 10 games. [SP]

---

## 4. Opponent and game-context adjustments

### Key findings
- **DvP is mostly noise.** FantasyTeamAdvice backtested it and found it "mostly noise and not overly predictive," and does not use it in projections. Switching defenses blur positions.\[20\] Team opponent 3P% takes about 33 games to become trustworthy (Narsu).\[5\] Opponent defence features improved points MAE by only 0.009.\[1\] [WS]
- **Pace is a style stat that stabilizes in about 4 games** (Narsu).\[5\] Use team-level adjusted pace and possessions rather than position-level allowances. [WS]
- **Home court:**
  - Teams average about +6.0 net rating at home versus on the road since 1999-00; Denver has the largest gap at +8.6 (Sportico).\[21\] [MS]
  - Entine & Small's Harvard study of 2,415 games in 2004-05 and 2005-06 found home teams outscored visitors by 3.24 points, of which 0.31 was attributable to the reduced rest the NBA schedule gives visitors. [MS]
  - DARKO notes home advantage "has been decreasing" and updates it daily. [WS]\[4\]
- **Rest/travel:**
  - In back-to-backs (2013–2020), Away→Home win probability was 54.4%, versus 39.2% for Away→Away and 36.8% for Home→Away. Each extra 500 km travelling home cut the win likelihood by about 4% (Charest et al., J Clin Sleep Med 2021). [WS]\[22\]\[23\]
  - Cook, Charest, Walch & Bender (Chronobiology International, 2022; 9,840 games, 2014–2018) also found the second night of a back-to-back "a robust predictor of performance disadvantage," with travel distance mattering more than circadian misalignment. [WS]
  - These are team-outcome effects; per-player stat effects are smaller and must be estimated. [SP]
- **Altitude:**
  - Denver has the NBA's strongest home-vs-road net-rating gap since 1999-00 (+8.6), and Utah, the league's other high-altitude team, ranks second (Sportico, 2024).
  - ESPN tracking: visiting players' average speed in Denver falls from 4.20 mph in Q1 to 3.89 mph in Q4.\[24\] [MS]
- **Referees:**
  - Crew effects exist. Price & Wolfers used referee fixed effects; the mean player foul rate was 4.43 per 48.\[25\]\[26\]
  - Published effects of crew *characteristics* are small; for example, the shortest crews called 0.147 more fouls per game.\[27\]
  - Betting-blog claims of a "~10 fouls per game" spread between crews are unsourced. [MS existence / SP size]\[28\]
  - Referee assignments are released the morning of games on official.nba.com, which is not in your listed sources. [DATA GAP]
- **Late-season tanking/resting** has no rigorous public quantification for player stats. [SP]

### Recommendations (Section 4)
1. **Game pace:** `poss_game = pace_A_adj × pace_B_adj / pace_league`.
   - Each team's pace is padded with about 4 league-average games of padding (consistent with Narsu) and decayed with h ≈ 15 games.
   - Then scale every per-possession rate: `minute_rate = per_poss_rate × poss_game/48`. [MS, standard convention]
2. **Implied team totals from cdn.nba.com spread/total:**
   - `home_implied = total/2 − spread_home/2` and `away_implied = total/2 + spread_home/2` (spread_home is negative when home is favored).
   - Use the implied total and |spread| as features; implied total proxies for pace × efficiency. [WS convention]
   - **DATA GAP:** check whether historical spreads/totals can be backfilled from cdn.nba.com for 2021-2025. If they cannot, train pre-2025 with a proxy (team net-rating-based expected margin and pace-based expected total) and treat market-derived features as a challenger once live data accumulates.
3. **Opponent adjustments at team level:** opponent-allowed rates per possession for the components (opp DREB% allowed, opp TOV% forced, opp FTr allowed, opp 3PA rate allowed, opp AST% allowed, opp BLK% rate), each padded per Narsu's stabilization counts. Avoid opponent 3P% allowed entirely. **Do not build DvP features.** Add them only if the feature registry proves they reduce out-of-sample CRPS.
4. **Context features:**
   - home
   - days_rest (0, 1, 2, 3+)
   - B2B sequence type (HH, HA, AH, AA)
   - travel_km since last game
   - time-zone shift (signed)
   - altitude flag (DEN, UTA) × visiting
   - games in the last 7 days
   - opponent rest differential
5. **Referees** [DATA GAP]: if you add official.nba.com assignments later, model crew FTA/foul rate with padding of about 20 crew-games. Gate it through the registry.
6. **Tanking/resting:** add `team_elim_or_clinched` (from standings), `games_remaining`, and `star_rest_rate_last_10` features from April onward. Expect the main effect to come through P(play) and minutes, not rates. [SP]

---

## 5. Recency weighting, hot hand and role changes

### Key findings
- **Use exponential decay by stat, not fixed last-N windows.** DARKO explicitly rejects "arbitrary endpoints, i.e., … the last X games." Its per-stat half-lives (Section 1) run from about 1 game (starting) to 1.5 seasons (3P%). [WS]\[4\]
- **The hot hand is real but tiny at the shot level and contested:**
  - Bocskocsky, Ezekowitz & Stein (83,000+ SportVU-tracked shots from 2012-13): +1.2 percentage points in make probability per additional prior make after controlling for shot difficulty, with a range of 1.2–2.4 pp.
  - Miller & Sanjurjo showed classic tests were biased against finding it.\[29\]\[30\]
  - Kondur & Shen (2026, SAGE), re-analysing 2014-15 shot logs, found no evidence for it and reported that adjusting for shot difficulty "reveals a reverse hot-hand effect."

  For game-level props, a 1–2 pp in-game shooting effect is negligible and not predictable before the game. [WS]
- **Real role changes show up first in minutes, starting status and shot volume.** Those are exactly the fastest-decaying stats in DARKO ("It believes a new role within a couple of games and a new shot diet within a few weeks, but a hot shooting month barely moves its view of a shooter"). [WS]\[4\]
- **Kalman filtering ≈ exponential decay.** The forecast of a Kalman filter with process noise depends on the past with exponentially decaying weights (Kozdoba et al.).\[31\] So a well-tuned decay is a defensible substitute for a full state-space model. [WS]

### Recommendations (Section 5)
1. Implement per-component exponential decay with half-lives initialized from DARKO and tuned in walk-forward. Provide the GBM with multiple decays per stat (short = 0.5h, base = h, long = 3h) so the trees can detect change. [WS]
2. **Do not add hot-hand or streak features** (last-3-game shooting %) except as registry challengers. Expect them to be rejected. [WS]
3. **Role-change detector** [SP thresholds]: flag when `|decayed_min_h2 − decayed_min_h15| > 6` or the start status changes, *and* the cause is identifiable (teammate Out, trade, coach change). When flagged, multiply usage and AST% half-lives by 0.5 for 10 games.
4. Add volatility features: decayed SD of minutes and of points per minute. These feed both the GBM and the dispersion model.

---

## 6. Distribution modeling and calibration

### Key findings
- **Count stats are overdispersed relative to Poisson.** At the season level, 3P makes showed a dispersion parameter of about 1.98 in a negative-binomial fit (squared2020). [MS]\[32\] A hierarchical Poisson model never produced Giannis's real 50-point game in 4,000 simulations; a negative binomial with *per-player* overdispersion fixed that (Binomial Basketball, prior overdispersion ~ Gamma(2,2)). [MS]\[33\]
- **Variance compression is a known failure.** A Stanford CS229 linear model predicted points with standard deviations "7.7 times less than the player's actual standard deviation."\[34\] Point models must be paired with an explicit dispersion model. [MS]
- **Well-calibrated intervals are achievable.** Split-conformal 80% intervals scaled by player volatility, calibrated on the prior season, hit 79.7–80.1% coverage across points, rebounds, assists, 3PM and minutes in the 2025-26 public backtest.\[1\] [MS]
- **Combo correlations come mainly from shared minutes and pace,** plus the internal structure of points (3PM ⊂ points). Practitioners note positive correlation within a player's lines after a usage spike, and possible negative correlation between teammates who compete for possessions.\[35\]\[36\] [MS — no peer-reviewed NBA prop correlation matrix found]

### Recommendations (Section 6)
1. **Generative simulation per player-game** (N = 10,000 draws):
   1. Draw availability (Section 3) and the game margin. Draw minutes from a fitted distribution (a mixture of a point mass at 0 and a truncated normal or gamma with mean and SD from Stage B), adjusted for the margin.
   2. Draw a **game latent factor** z_game ~ N(0, σ_pace²) that shifts possessions for both teams. Draw a **player latent factor** z_player ~ N(0, σ_p²) that multiplies all of the player's volume rates (shared "on/off night"). [SP structure]
   3. For each component c, set λ_c = rate_c × minutes × exp(β_c·z_player) × pace_mult. Draw a count from gamma-Poisson (NB) with per-player, per-stat dispersion θ, shrunk hierarchically.
      - Attempts: FG2A, FG3A, FTA.
      - Makes: Binomial(attempts, shrunk %), with a beta draw on the % to capture talent uncertainty.
      - Rebounds: DREB/OREB as NB on opportunities.
      - AST, STL, BLK, TOV as NB.
   4. Points = 2·FG2M + 3·FG3M + FTM. Combos are sums *within the same draw*, which preserves the correlations.
2. **Fit the dispersion and latent-factor variances** by matching the empirical residual covariance matrix of (PTS, REB, AST, 3PM, STL, BLK, TOV) from walk-forward predictions. Check with a Gaussian-copula alternative as a challenger. Steals and blocks are low-count, so Poisson is often nearly adequate; test the dispersion θ → ∞ case. [MS]
3. **Calibration metrics** (computed nightly, per stat and per minutes bucket):
   - CRPS (primary; use the sample-based estimator on the simulation draws).
   - Pinball loss at τ ∈ {0.1, 0.25, 0.5, 0.75, 0.9}.
   - Coverage of the 50% and 80% intervals (targets ±2 pp).
   - PIT histogram uniformity.
   - For discrete stats, randomized PIT.
   - MAE of the median.
   - Bias of the mean.
   - Also report probability-of-exceeding calibration at common thresholds (e.g., P(PTS ≥ 20)) through reliability curves and Brier score.
4. **Post-hoc recalibration:** apply split-conformal or quantile-mapping corrections fitted on a trailing 60-day window, but only when coverage deviates by more than 3 pp. [MS]

---

## 7. ML approaches and realistic accuracy targets

### Key findings
- **The best public, leakage-safe, game-level benchmark found** is a GitHub project with 131,291 player-games (2021-22 to 2025-26), 63 features computed only from earlier games, trained on 2021-25 and tested once on 2025-26.\[1\] MAE results:

| Stat | Season-average baseline | Ridge | Random forest | GBM | GBM gain |
|---|---|---|---|---|---|
| Points | 4.70 | 4.53 | 4.53 | **4.47** | 5.0% |
| Rebounds | 1.93 | 1.89 | 1.88 | **1.85** | 3.8% |
| Assists | 1.37 | 1.34 | 1.34 | **1.31** | 4.4% |
| 3PM | 0.90 | 0.90 | 0.89 | **0.84** | 6.3% |
| Minutes | 5.32 | 4.74 | 4.67 | **4.62** | 13.1% |

  [MS — not peer-reviewed. The sample includes low-minute players, which shrinks absolute MAE. Prop-relevant starters will have higher absolute MAE, roughly 5–6.5 for points (SP), so report errors by minutes bucket.]
- **The gain over strong baselines is small (4–6%).** Gains come from minutes and availability, not from fancier learners: ridge, RF and GBM sit within 0.06 points MAE of each other.\[1\] [MS]
- **DARKO** (decay + Kalman + GBDT combiner, with context adjustments) is the strongest public box-score projection system. It beat commercial DFS projections on every stat except minutes. [WS]\[4\]
- **Many published "NBA player prediction" papers report MAE ~1.3–1.6 or R² > 0.98.** Those predict season averages or use same-game box-score inputs such as FGM and minutes played.\[37\]\[38\]\[39\]\[40\] That is leakage, and their numbers are not comparable. [WS]

### Recommendations (Section 7)
1. **Baselines to beat (always report them):**
   - (a) season-to-date average
   - (b) last-10 average
   - (c) padded, decayed per-minute rate × decayed minutes, with no ML (the "DARKO-lite" structural baseline)

   The LightGBM model must beat (c), not just (a).
2. **Initial targets on all player-games ≥ 1 minute:** PTS MAE ≤ 4.45, REB ≤ 1.84, AST ≤ 1.30, 3PM ≤ 0.84, MIN ≤ 4.6. Also report the subset with projected minutes ≥ 24. [MS]
3. **Model layout:**
   - LightGBM predicts **minutes** (mean and quantiles) and **per-minute component rates** (Tweedie or Poisson objective on counts with a log(minutes) offset via init_score, or regression on shrunk rates).
   - Structural padded/decayed estimates are input features, the stacking approach DARKO uses.
   - Hyperparameter starting point: num_leaves 31, learning_rate 0.03, min_data_in_leaf 200, feature_fraction 0.8, bagging_fraction 0.8, lambda_l2 1.0, early stopping on a time-held-out fold.
   - Train on all players. Include player-ID only as target-encoded, decayed features, never as a raw categorical.

---

## 8. Pitfalls: leakage, validation, drift, retraining

### Key findings
- **Leakage:** the backtest project enforces `shift(1)` on every rolling stat. Its unit test rewrites one date's results, rebuilds all features, and fails if any feature on or before that date changes.\[1\] [MS — an excellent pattern to copy]
- **The main non-obvious leakage source is hindsight availability:** knowing who actually played. Box scores list only players who played.\[1\] A model trained on realized lineups is unrealistically optimistic. In one public team-level model, hindsight availability explained a large share of the model-vs-market gap. The fix is to use the injury report as published before tip. [WS]\[19\]
- **Drift:** home advantage declines over time (DARKO, Sportico).\[41\]\[42\] League offensive efficiency rises within a season (DARKO seasonality).\[4\] Rules and pace change across seasons. [WS]
- **Small per-player samples:** solved by padding and hierarchical priors (Section 1), not by per-player models. [WS]

### Recommendations (Section 8)
1. **As-of timestamps everywhere.** Every feature row carries `asof_ts`, set to the target game's tip-off minus 60 minutes (configurable). Injury status comes from the last report ≤ asof_ts. Spreads come from the last snapshot ≤ asof_ts. Never use the final box-score DNP list. Copy the "perturb future → features unchanged" unit test.
2. **Walk-forward protocol:**
   - Expanding window, retrained daily or weekly.
   - Tune hyperparameters, padding and half-lives only on 2021-22/2022-23.
   - Report 2023-24, 2024-25 and 2025-26 as one-shot tests, each season reported separately.
   - Allow a 1-day embargo between train end and prediction date.
3. **Feature registry (keep only out-of-sample-improving features):**
   - Each feature group gets a candidate flag.
   - Evaluate it by blocked time-series CV on the last 4 monthly folds.
   - Accept only if mean ΔCRPS < 0 in ≥ 3 of 4 folds *and* a paired bootstrap (game-clustered) gives p < 0.05.
   - Re-audit accepted features quarterly and drop any whose permutation-importance contribution to CRPS is no longer negative. [SP thresholds; WS principle]
4. **Champion/challenger:**
   - Train the challenger daily. Shadow-score it for ≥ 14 days, with at least 1,500 player-games.
   - Promote only if (a) overall CRPS is lower with a Diebold-Mariano / game-clustered bootstrap p < 0.05, (b) no individual stat's CRPS worsens by > 1%, and (c) 80% coverage is within 77–83%.
   - Keep the last three champions for instant rollback.
5. **Drift monitors:** a rolling 14-day bias and coverage per stat. If |bias| exceeds 0.5 SD of the residual or coverage leaves 75–85%, trigger an alert and a forced retrain. At season start, freeze promotions for the first 2 weeks, while the priors dominate.
6. **Reproducibility:** version the raw pulls (nba_api / cdn JSON / injury PDFs) immutably with fetch timestamps. nba_api backfill should be rate-limited (e.g., 1 request / 0.6 s with retries) from the residential IP.

---

## Data availability summary
| Need | Source | Status |
|---|---|---|
| Box scores, tracking (potential assists, rebound chances), team pace | nba_api / NBA.com stats | Available |
| Live schedule, scoreboard, box scores, game spreads/totals | cdn.nba.com | Available live; **historical spread/total backfill uncertain [DATA GAP]** |
| Injury status as of tip | Official NBA injury report PDFs (2021-22+) | Available; must scrape and parse (URL pattern needs verification) |
| Status → play-rate table | Derive yourself | **No published NBA data [DATA GAP]** |
| Referee assignments | official.nba.com | **Not in listed sources [DATA GAP]** |
| Travel distance, time zones, altitude | Static arena-coordinates table | Build once |
| Draft position / height for rookie priors | NBA.com draft & combine endpoints, hoopR | Available |

## Caveats
- The best accuracy benchmark is a single unreviewed GitHub project. The injury play-rate figures are NFL-derived placeholders. The blowout-minutes and referee magnitudes are practitioner estimates. All three must be re-estimated on your own data in the first backtest.
- Medvedovsky's full per-stat padding table is only an image, so the padding values here mix his 3P% figure with beta-binomial fits. The two methods are similar in spirit but not identical: rest-of-season prediction versus between-player prior.
- Team-level travel and back-to-back findings measure win probability, not individual counting stats. Translate them into features and let the model estimate their effect sizes rather than hard-coding them.

## Sources

1. [GitHub - ibraheem-s234/nba-player-prediction](https://github.com/ibraheem-s234/nba-player-prediction)
2. [NBA Stabilization Rates and the Padding Approach](https://kmedved.com/2020/08/06/nba-stabilization-rates-and-the-padding-approach/)
3. [Empirical Bayes-ketball | tothemean](https://www.tothemean.com/2020/09/06/empirical-bayes.html)
4. [What is DARKO? — DARKO DPM](https://www.darko.app/about)
5. [Nylon Calculus: When can we trust a team’s stats?](https://fansided.com/2017/12/21/nylon-calculus-team-stats-noise-stabilization-thunder/)
6. [Do Blowouts Kill NBA Prop Overs? We Measured It - DataStreak](https://thedatastreak.com/insights/nba-blowouts-4th-quarter-props)
7. [Accurately Predicting Minutes in NBA DFS](https://rotogrinders.com/fantasy/lessons/accurately-predicting-minutes-nba-dfs)
8. [Celtics' Jayson Tatum Reveals Key Injury Update Amid Minutes Restriction](https://heavy.com/sports/nba/boston-celtics/jayson-tatum-injury-update-minutes-restriction/)
9. [excited stephen curry minutes restriction](https://africa.espn.com/nba/story/_/id/28844528/excited-stephen-curry-minutes-restriction)
10. [Bulls' LaVine, Vucevic to play with minutes restriction in return from injuries](https://www.cbsnews.com/amp/chicago/news/bulls-lavine-return)
11. [The Art of the Minute Restriction: Why NBA Teams Carefully Manage Player Playtime - Oreate AI Blog](https://www.oreateai.com/blog/the-art-of-the-minute-restriction-why-nba-teams-carefully-manage-player-playtime/82d7cfedf4ec1f7e1ba5a6d8a0afb0e4)
12. [Jayson Tatum to face heavy minutes restriction in Celtics comeback - Basketnews.com](https://basketnews.com/news-242456-celtics-reveal-minutes-plan-for-jayson-tatum-comeback.html)
13. [The Art of the Minutes Restriction: Balancing Health and Performance in the NBA - Oreate AI Blog](https://www.oreateai.com/blog/the-art-of-the-minutes-restriction-balancing-health-and-performance-in-the-nba/1cd60aa9c4c1be15fc134b907dfe9c26)
14. [Which Rate Stats Correlate More With a Player’s Role Than His Skill? » Basketball-Reference.com Blog » Blog Archive](https://www.basketball-reference.com/blog/index1540.html?p=9776)
15. [Sabermetric Research: Do players "steal" rebounding opportunities from teammates?](http://blog.philbirnbaum.com/2011/01/do-players-steal-rebounding.html)
16. [Chance to Play: Questionable vs. Doubtful - Footballguys](https://www.footballguys.com/article/2024-injury-index-chance-to-play-questionable-vs-doubtful)
17. [nfl streamlines injured players game status removes probable designation](https://africa.espn.com/nfl/story/_/id/17361111/nfl-streamlines-injured-players-game-status-removes-probable-designation)
18. [GitHub - mxufc29/nbainjuries: Package for accessing historical and real-time NBA player injury data. · GitHub](https://github.com/mxufc29/nbainjuries)
19. [Pregame availability: the NBA injury report as it stood before tip by Dave356w · Pull Request #12 · Dave356w/nba-matchups](https://github.com/Dave356w/nba-matchups/pull/12)
20. [NBA DvP Rankings 2025-26](https://fantasyteamadvice.com/nba/dvp)
21. [Denver Nuggets Home Court Advantage Is NBA's Strongest Due to Altitude](https://www.sportico.com/leagues/basketball/2024/denver-nuggets-home-court-advantage-1234777526/)
22. [Impacts of travel distance and travel direction on back-to-back games in the National Basketball Association](https://link.springer.com/content/pdf/10.5664/jcsm.9446.pdf)
23. [295 Impacts of travel distance and travel direction on back-to-back games in the National Basketball Association (NBA)](https://academic.oup.com/sleep/article/44/Supplement_2/A118/6260128)
24. [NBA Finals 2023: How the Denver Nuggets' altitude advantage takes air out of opposing teams - ESPN](https://www.espn.com/nba/story/_/id/37762170/nba-finals-2023-how-denver-altitude-gives-nuggets-edge)
25. [Quantifying implicit biases in refereeing using NBA referees as a testbed](https://www.nature.com/articles/s41598-023-31799-y)
26. [Racial Discrimination Among NBA Referees Joseph Price Department of Economics](https://faculty.wharton.upenn.edu/racial-discrimination-among-nba-referees-publishedpaper-file/)
27. [Study Of NBA Refs Highlights 'Napoleon Complex'](https://www.wbur.org/onlyagame/2014/11/08/paul-gift-nba-referees-foul)
28. [NBA Referee Tendencies and Betting](https://nbabettingsystem.com/articles/nba-referee-tendencies-and-betting/)
29. [An evaluation of the hot-hand hypothesis in the NBA when accounting for shot difficulty - Arya Kondur, Weining Shen, 2026](https://journals.sagepub.com/doi/10.1177/17479541251374788)
30. [Is it a fallacy to believe in the hot hand in the NBA three-point contest? - ScienceDirect](https://www.sciencedirect.com/science/article/abs/pii/S0014292121001240)
31. [On-Line Learning of Linear Dynamical Systems: Exponential Forgetting in Kalman Filters](https://arxiv.org/pdf/1809.05870)
32. [Basics in Negative Binomial Regression: Predicting Three Point Field Goal Percentages - Squared Statistics: Understanding Basketball Analytics](https://squared2020.com/2017/08/20/basics-in-negative-binomial-regression-predicting-three-point-field-goal-percentages/)
33. [Predicting Sensational Stats, pt 3](https://medium.com/@BinomialBasketball/predicting-sensational-stats-pt-3-57df23affb0b)
34. [Predicting NBA Player Performance Kevin Wheeler Introduction](https://cs229.stanford.edu/proj2012/Wheeler-PredictingNBAPlayerPerformance.pdf)
35. [PrizePicks Correlation Strategy For NBA Pick'em Entries](https://www.stokastic.com/articles/dfs-strategy/nba-pickem-correlation-strategy)
36. [What Are Player Props? NBA Prop Bets Explained](https://www.edgebetting.ai/betting-education/player-props)
37. [Enhancing Basketball Team Strategies Through Predictive Analytics of Player Performance](https://doi.org/10.3390/electronics14112177)
38. [Leveraging Machine Learning for Predicting NBA Player Performance - NHSJS](https://nhsjs.com/2025/leveraging-machine-learning-for-predicting-nba-player-performance/)
39. [Full article: The application of machine learning and deep learning in sport: predicting NBA players’ performance and popularity](https://www.tandfonline.com/doi/full/10.1080/24751839.2021.1977066)
40. [NBA Player Score Prediction Based on Machine Learning](https://www.scitepress.org/publishedPapers/2023/128017/pdf/index.html)
41. [Home Court/Ice/Field Advantage by Sport: 2026 Data Analysis](https://app.olympus-bets.com/guides/home-court-advantage)
42. [NBA Home Court Advantage Is Disappearing: 43 Years of Data Exposed the Cause](https://sparkletechnologies.com/blog/nba-disappearing-home-court-advantage)
