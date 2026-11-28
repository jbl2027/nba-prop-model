# NCAAM model: first paper week + factor study (2026-11-27)

Scratch scripts: session scratchpad nc_*.py (paper = v_ncaab_paper; history = data/ncaab/m2_preds.parquet, 2020-2027;
live closes = PropLine Pinnacle is_closing). All numbers at -110 unless the bet is a moneyline.

## Live paper, 11/21-11/27 (graded)

| market | rule | bets | W-L | units | ROI | CLV | beat close |
|---|---|---|---|---|---|---|---|
| spread | 10 AM | 49 | 25-22 | +0.4 | +0.9% | +1.01 pts | 82% |
| spread | opener | 50 | 29-21 | +5.5 | +10.9% | +1.55 pts | 88% |
| total | 10 AM | 29 | 13-16 | -4.0 | -14.0% | +0.72 pts | 73% |
| total | opener | 20 | 7-13 | -6.7 | -33.4% | +1.40 pts | 79% |
| ml model | 10 AM | 104 | 48-56 | +7.6 | +7.3% | -0.3 pp | 40% |
| ml model | opener | 133 | 62-71 | +13.6 | +10.2% | +1.4 pp | 59% |
| ml mismatch | 10 AM | 20 | 7-13 | +10.2 | +51% | +0.6 pp | 65% |
| ml mismatch | opener | 50 | 21-29 | -0.7 | -1.4% | +1.3 pp | 56% |

- Spreads: CLV is the strongest signal we have (82-88% beat Pinnacle's close), matching 2024-26 history.
- Totals: positive CLV but losing; 43 of 49 bets were overs (history: 96% of model totals bets are overs). Weekly
  over% across ALL games swings 40% -> 60% -> 48%: a week is noise for totals.
- 10 AM moneylines lose to the close (40%); only the opener ML shows CLV. History found no ML edge (M3).
- Model accuracy (310 live games): margin MAE 10.18 vs Pinnacle close 9.91 (open 9.95); total 13.6 vs 13.23. The model
  does not out-predict the close; its edge is predicting the MOVE (corr(model gap at open, line move) = 0.29 spread,
  0.23 total).

## Factor study vs the line (2024-26 scan, then 2020-23 holdout + 2027 live)
Every matchup-page factor (four factors for / against, 3PA share, 3P% for / against, rest, travel miles, time zones,
altitude, Colley, games played, spread size, home fav, neutral, conference, tempo) correlated with the ATS / O-U result
vs the close: all |r| < 0.03. The market prices team stats.

One factor survived: **3-point luck** = (team 3P% - 3P% allowed) minus the opponent's. Bet against the luckier team
when |luck| >= 7.5 pts, both teams 5+ games, vs the CLOSE:

| season | 2020 | 2021 | 2022 | 2023 | 2024 | 2025 | 2026 | 2027 live (3+ games) |
|---|---|---|---|---|---|---|---|---|
| bets | 947 | 720 | 888 | 845 | 938 | 997 | 908 | 257 |
| ATS | 51.2% | 53.5% | 53.2% | 55.9% | 54.1% | 53.4% | 55.3% | 50.2% |

By month (all seasons): Nov 52.0%, Dec 53.4%, Jan 53.5%, Feb 52.3%, Mar 59.8%. A December-on effect; November is
noise (live 2027 agrees). Our ratings use points per possession, so they absorb the same 3P luck the market does.

Dead ends vs the close: travel 1000+ miles, conference road dogs, home favorites 10+, 20+ dogs, altitude overs, rest,
high 3P% defenses / offenses for totals.

## Model bets at the open by factor (2024-26, frozen M4 rule)

| spread split | bets | ATS | CLV |
|---|---|---|---|
| all | 1981 | 54.5% | +1.13 |
| neutral site | 356 | 64.5% (59 / 63 / 70 by season) | +3.00 |
| home side | 1080 | 53.4% | +0.89 |
| away side (true road) | 545 | 50.0% (53 / 52 / 47) | +0.39 |
| spread 16+ | 512 | 51.7% | +0.84 |
| both teams 5+ games | 909 | 55.5% | +1.66 |
| home/neutral and spread < 16 | 1469 | 55.4% (54 / 57 / 54) | +1.24 |

Totals: EV >= 6% 55.8 / 62.8 / 57.1% by season; EV 2-4% = break-even (52.1%). Non-conference totals 55.3% vs
conference 52.4%. Live: neutral spreads 57% / 92% beat close; dogs 59% vs favs 48.5% (small).

## Candidates (paper only, user's go; review ~12/7-10)
1. Spread tier "core": home or neutral side, spread < 16 (history 55.4%, every season).
2. Totals threshold EV >= 6% (history every season > 55%); 2-4% totals add nothing.
3. 3P-luck: model challenger (de-lucked ratings: expected 3P% in place of actual) or a standalone December tracker.
4. Moneylines: opener only; drop 10 AM ML from consideration.
