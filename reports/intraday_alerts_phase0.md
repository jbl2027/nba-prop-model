# Intraday edge alerts: Phase 0 backtest (2026-12-05)

Question (user): if we polled odds much more often and sent an ntfy alert the moment a NEW edge appears, would those
alerts make money the way the 10 AM board does? Research only, nothing live changed.

Scripts: `research/intraday_2026_12/`. `build.py` pulls the data; `replay.py` replays the live v2 rule at every pull;
`analyze.py` and `filters.py` grade the results; `pretip_bt.py` and `pretip_an.py` run the quick pre-tip check.
Data: 11/8-12/4, every stored prop_lines row, every live projection version with its distribution, and box scores.

Method: the live v2 rule (`sql/007` edge_calc math, frozen `edge_rule_config` / `edge_rule_centers`, fit through 11/17,
so 11/19+ is out of sample) is replayed slate-wide at every stored odds pull (~21-29 a day: hourly, plus :27/:47 from
10-14 ET, plus 8-13 min before each tip).
- Each pull uses each key's latest row at or before the pull and each player's latest live projection.
- Alert = a (prop, side) flagged after the morning run that was not a morning flag, at its first appearance.
- Graded at that pull's best flagged offer. PrizePicks is priced at -119.
- CLV = EV at the alert price under the closing consensus, moved to the alert line with the sim shape.

**Parity check:** the replayed morning flags for 11/19-12/4 went 85-58-6, +22.1u. The real record is 85-57-6, +23.6u.

## Results

| set | record | units | ROI | beat close | per day |
|---|---|---|---|---|---|
| morning flags (record), 11/19-12/4 | 85-58-6 | +22.1 | +14.8% | 69% | 9.9 |
| all new intraday alerts, 11/19-12/4 | 813-634-11 | +111.7 | +7.7% | 73% | 97 |
| sportsbooks, all 11/8-12/4 | 956-846 | +71.9 | +4.0% | 68% | 69 |
| sportsbooks, 30+ min before tip, EV >= 8% | 110-78 | +27.2 | +14.5% | 72% | 7.2 |
| sportsbooks, confirmed at next pull, 30+ min, EV >= 5% | 106-71 | +32.4 | +18.3% | 74% | 6.8 |
| alerts in the last 30 min before tip | 247-249 | -18.4 | -3.7% | 83%* | 19 |

\*A close that's minutes away makes the CLV number nearly automatic.

- New edges keep appearing all day and beat the close about 70% of the time. The value is real, but at about 100 a day
  the stream is far too much to notify, and the average edge is small.
- Filtering to EV >= 8%, or to edges confirmed at a second pull, gives about 7 a day at +14-18% ROI. This rests on
  only 26 days: t ~2 with days as the unit.
- "Top N a day by EV" (+20-33%) is NOT usable: it ranks the whole day with hindsight.
- Speed: 71% of sportsbook alerts were gone by the next stored pull (median 40 min). Alerts still there at the next
  pull did better (+11.5%) than ones that vanished (+2.1%), so a stale price that lasts is a better bet than one that
  flickers.
- PrizePicks legs: new PrizePicks legs at p >= 55% hit 57.2% (801 legs, 31 a day; break-even 54.25%). Legs at
  p >= 60% hit 59.7% (139).
- PrizePicks 5-pick Flex slips:
  - Rule: alert a new slip when 2+ legs differ from every slip already sent that day.
  - The first intraday slip each day returned +10% ROI over 26 slips: positive, but noise at this size.
  - Slips overlap, and "best slip of the day" uses hindsight, so the +48% across all slips overstates it.

## Candidate rule, frozen for Phases 1-2 (no change to the live site)

**Sportsbooks.** Alert when a prop that wasn't flagged in the morning becomes a v2 flag:
- the bet is 30+ minutes before tip;
- and either EV >= 8% at the first pull, or the edge is still flagged at the next pull with EV >= 5%.
- That's about 7 a day; one alert per prop and side.

**PrizePicks.** Alert a 5-pick Flex built by the optimizer rule:
- legs at p >= 55%, one per player, no two teammates' points overs, 2+ teams;
- a new slip only when it includes at least one new intraday leg and differs by 2+ legs from the slips already sent;
- every leg is 30+ minutes before tip; at most about 3 a day;
- the alert lists the legs, the slip EV and a suggested stake.

**Go / no-go after Phase 2** (10-minute polling, alerts paper-logged for 2-3 weeks):
- sportsbook alerts at least break even with a 65%+ beat-the-close rate;
- the median alert price is still there 10 minutes later.
