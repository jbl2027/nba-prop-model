"""Tool launch week (user 2026-11-21): one r/PropPredictor walkthrough post a day, 11/22-11/27 (no Thanksgiving post),
each with a code-made card. Stored in content_posts slot 'launch' (sql/057) for the Content page. Reddit only: the
X / Threads posts wait for the launch videos, so nothing goes to Buffer.
    python -m scripts.launch_week [--store supabase|local] [--only 2026-11-22]
Numbers: backtests are labelled as backtests; no live alt 3PM number (it would go stale before the post)."""
from __future__ import annotations

import argparse
import datetime as dt

from nbaprops.content import cards
from scripts.content import out_dir, store_posts

SITE = "theproppredictor.com"
SIGNOFF = ("All five tools are free for members right now. Paid plans start in January; founding-member signup is on "
           f"the Today page if you want first access.")

POSTS = {
    "2026-11-22": dict(
        tool="Fair Odds Calculator", path="/tools",
        title="Tool week, day 1: the Fair Odds Calculator (check any prop's price before you bet it)",
        card={"type": "stats", "title": "Fair Odds Calculator",
              "stats": [{"label": "Lines", "value": "Any"}, {"label": "Books compared", "value": "8"},
                        {"label": "Tells you", "value": "Fair odds"}, {"label": "And", "value": "Your EV"}],
              "note": "Tool week, day 1 of 5"},
        body=f"""Paid plans start in January, so this week I'm doing one walkthrough a day of the tools members get. All of them are free right now with an account.

Day 1 is the Fair Odds Calculator.

What it does

Pick a player, a stat and a line. You get:
- our chance the prop goes over or under
- the fair odds for that chance
- your expected return at the price you're looking at
- every sportsbook's main line for that stat, with the EV at each book

It works at any line, so alt lines and PrizePicks numbers are fine too.

Where the chance comes from

It's the same rule behind every pick on the Tracker. We take the no-vig price from every sportsbook, move it to your line using the shape of our 10,000-game simulation, then nudge it toward our model. The simulation on its own is overconfident, so the market does most of the work and the model adjusts it.

How to use it

Say someone posts an over 27.5 at -115. Type it in. If the EV is negative, the price is the problem, however good the write-up sounds. If it's positive, the book table shows who has the best number.

At the bottom there's an odds converter too: any price to a win chance, and the vig taken out of a two-sided line.

Try it: {SITE}/tools

{SIGNOFF}

Tomorrow: NBA Player Research. Questions or something you want added? Comments are open."""),

    "2026-11-23": dict(
        tool="NBA Player Research", path="/player",
        title="Tool week, day 2: NBA Player Research (game log, lines and our projection on one page)",
        card={"type": "stats", "title": "NBA Player Research",
              "stats": [{"label": "Game log", "value": "vs line"}, {"label": "Tonight", "value": "Full curve"},
                        {"label": "Sportsbooks", "value": "Every line"}, {"label": "Our picks", "value": "Graded"}],
              "note": "Tool week, day 2 of 5"},
        body=f"""Day 2 of tool week.

Researching one prop usually means four tabs: a box score site, a sportsbook, an injury feed and your notes. NBA Player Research puts it on one page.

Search any player and you get:
- his game log, with the sportsbook line and our pre-game projection next to what he actually did
- tonight's projection with the full range of outcomes, so you can see how often 25+ is realistic and not just one number
- every sportsbook's current line for each stat
- how our flagged picks on him have graded, losses included

The check I'd do first

Look at his minutes in the last five games before his points. An over that hit 8 of 10 in 36 minutes looks very different at 28 minutes. Minutes are the first thing our model projects for the same reason, and the game log shows them right next to the line.

Second check: did the line move? If every book is a point off where it opened, somebody knows something, and it's worth a minute on the injury report before you bet it.

Try it: {SITE}/player

{SIGNOFF}

Tomorrow: the PrizePicks Optimizer, and why we never build 2 or 3-pick entries."""),

    "2026-11-24": dict(
        tool="PrizePicks Optimizer", path="/tools?tool=pp",
        title="Tool week, day 3: the PrizePicks Optimizer, and the math on why 2-pick entries lose",
        card={"type": "stats", "title": "PrizePicks Optimizer",
              "stats": [{"label": "Break-even, 6 Flex", "value": "54.2%"}, {"label": "Break-even, 2 Power", "value": "57.7%"},
                        {"label": "Legs listed at", "value": "55%+"}, {"label": "Backtest hit rate", "value": "60.5%"}],
              "note": "Tool week, day 3 of 5 · backtest: 172 legs, Nov 8-19"},
        body=f"""Day 3 of tool week, for the PrizePicks crowd.

Start with the break-even. At standard payouts, this is how often each leg has to hit for an entry to break even:

- 2-pick Power (3x): 57.7%
- 3-pick Power (5x): 58.5%
- 3-pick Flex: 59.1%
- 4-pick Flex: 56.9%
- 5-pick Flex: 54.25%
- 6-pick Flex: 54.2%

The short entries need the best legs, and that's backwards from how most people play them. Even with 57% legs, 2 and 3-pick entries lose money. So the optimizer only builds 5 and 6-pick Flex.

What it does

It lists every open PrizePicks prop with our chance of hitting. Our chance blends tonight's simulation with the sportsbook market at the same line, so a leg only makes the list at 55% or better when the books agree it's likely. Then it builds the slip, picks the entry type, and suggests a stake (quarter Kelly).

It also warns you when legs move together. Legs from different players are close to independent (we checked 400k+ pairs). Same player is a different story: points and PRA on one guy are basically the same bet twice.

The record

In a backtest from Nov 8 to Nov 19, the legs at 55%+ hit 60.5% (172 legs). That's a backtest and a small sample, so read it as "the rule clears the bar" and not as a promise. Expect losing nights, a 6-pick Flex swings a lot.

PrizePicks changes payouts by state and promo, so you can edit them in the tool.

Try it: {SITE}/tools?tool=pp

{SIGNOFF}

Tomorrow: the Boost Calculator, just in time for holiday-week promos."""),

    "2026-11-25": dict(
        tool="Boost Calculator", path="/tools?tool=boost",
        title="Tool week, day 4: the Boost Calculator (is that profit boost actually worth it?)",
        card={"type": "stats", "title": "Boost Calculator",
              "stats": [{"label": "Break-even, straight", "value": "10%"}, {"label": "Break-even, 3 legs", "value": "17.5%"},
                        {"label": "Break-even, 5 legs", "value": "27%"}, {"label": "Bets it picks", "value": "3"}],
              "note": "Tool week, day 4 of 5 · break-even on coin-flip legs at -110"},
        body=f"""Day 4 of tool week. Holiday week brings extra sportsbook promos, so this one's timely.

A profit boost isn't automatically free money. The book's juice stacks up on every leg of a parlay, and the boost has to beat all of it first. On coin-flip legs at -110, this is the boost you need just to break even:

- straight bet: 10%
- 2 legs: 13.4%
- 3 legs: 17.5%
- 4 legs: 22%
- 5 legs: 27%

So a 25% boost on a 5-leg parlay of random -110 legs is still a losing bet. With legs that actually have an edge, it's a different story.

What the calculator does

Enter the promo: book, boost %, max bet, max boost winnings, max payout, minimum legs, minimum odds. There are presets for the common ones.

Then it searches every open prop at that book, using our win chance for each leg and one leg per game so the legs don't move together, and gives you three bets:
- Recommended: the best balance of edge and risk (most bankroll growth)
- Most EV: the biggest expected profit, usually longer odds, loses more often
- Safest: the highest chance to win that's still +5% EV

Or build your own: add legs from tonight's props or type odds in, and it shows the EV with and without the boost, the break-even boost, and a stake size. Watch the max-winnings cap, on long parlays it can wipe out most of the boost.

Try it: {SITE}/tools?tool=boost

{SIGNOFF}

No post on Thanksgiving. Friday: the Alt 3PM Ladder."""),

    "2026-11-27": dict(
        tool="Alt 3PM Ladder", path="/tools?tool=alt3pm",
        title="Tool week, day 5: the Alt 3PM Ladder (which 1+/2+/3+ threes rung is mispriced?)",
        card={"type": "stats", "title": "Alt 3PM Ladder",
              "stats": [{"label": "Bets (backtest)", "value": "268"}, {"label": "Units (backtest)", "value": "+52.6u"},
                        {"label": "ROI (backtest)", "value": "+19.6%"}, {"label": "Beat close (backtest)", "value": "80%"}],
              "note": "Tool week, day 5 of 5 · backtest Oct 30-Nov 17"},
        body=f"""Last day of tool week, and this one is the second strategy on our Tracker.

Books sell threes as a ladder: 1+, 2+, 3+, 4+ and up, each with its own price. The main over/under 3PM line is the sharpest number they post, because it gets the most action. The alt rungs are priced separately and often don't line up with it.

How it works

1. Take every sportsbook's main 3PM line (like over 2.5 at -115) and strip out the vig. That's the market's fair chance.
2. Carry that chance up and down the ladder with the shape of our simulation, so every rung gets a fair price.
3. Compare with the best price across books. A rung is flagged when a book pays at least fair, 2+ books offer it, and it's +600 or shorter.

Only players we expect to play (90%+). Prices refresh hourly and before each tip.

The record

Backtest, Oct 30 to Nov 17: 268 bets, +52.6 units, +19.6% ROI, and the price moved our way by the close on 80% of them. That's a backtest, graded afterwards. Live tracking started Nov 19 and had a cold start. Every live play is on the Tracker, wins and losses, so you can judge it yourself.

Most of these are plus-money, so you'll lose more bets than you win and still be up if the prices are right. Size them small.

Try it: {SITE}/tools?tool=alt3pm

That's tool week: fair odds, player research, PrizePicks, boosts and alt threes. {SIGNOFF}

Which tool should we build next? Tell me in the comments."""),
}


def build(day: dt.date, store: str) -> None:
    p = POSTS[str(day)]
    png = cards.render(cards.studio_card(p["card"], f"{day:%b} {day.day}"),
                       out_dir(day) / "launch.png")
    post = {"name": "launch_reddit", "platform": "reddit", "title": p["title"], "body": p["body"], "image": "launch.png",
            "post_at": "12:00 PM"}
    store_posts(day, "launch", [post], {"launch.png": png}, store)
    print(f"{day} {p['tool']}: stored ({store})")


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--store", default="local", choices=["local", "supabase"])
    ap.add_argument("--only")
    a = ap.parse_args()
    for d in POSTS:
        if a.only and d != a.only:
            continue
        build(dt.date.fromisoformat(d), a.store)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
