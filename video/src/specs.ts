// Per-tool copy for the launch videos (tool week, user 2026-11-21). Backtest numbers are labelled.
export type Stat = { value: string; label: string };
export type Spec = { hook: string; hookAccent: string; tool: string; stats: Stat[]; outro: string };

export const SPECS: Record<string, Spec> = {
  fair_odds: { hook: "Is that prop price", hookAccent: "actually fair?", tool: "Fair Odds Calculator",
    stats: [{ value: "Any", label: "line, any player" }, { value: "8", label: "sportsbooks compared" }, { value: "EV", label: "at your price" }],
    outro: "Check any prop in 10 seconds" },
  player: { hook: "Four tabs of research.", hookAccent: "One search.", tool: "NBA Player Research",
    stats: [{ value: "Every", label: "game vs the line" }, { value: "Full", label: "range for tonight" }, { value: "Graded", label: "our picks on him" }],
    outro: "Do your homework in one place" },
  pp: { hook: "Stop guessing", hookAccent: "your PrizePicks slip.", tool: "PrizePicks Optimizer",
    stats: [{ value: "54.2%", label: "break-even per leg (6 Flex)" }, { value: "55%+", label: "legs we list" }, { value: "60.5%", label: "legs hit (backtest, 172)" }],
    outro: "Build tonight's slip" },
  boost: { hook: "Got a profit boost?", hookAccent: "We'll pick the bet.", tool: "Boost Calculator",
    stats: [{ value: "10%", label: "break-even boost, straight" }, { value: "17.5%", label: "break-even, 3 legs" }, { value: "3", label: "best bets for any promo" }],
    outro: "Check your next boost" },
  alt3pm: { hook: "1+, 2+, 3+ threes.", hookAccent: "Which rung is off?", tool: "Alt 3PM Ladder",
    stats: [{ value: "268", label: "bets (backtest)" }, { value: "+19.6%", label: "ROI (backtest)" }, { value: "80%", label: "beat the close (backtest)" }],
    outro: "See tonight's ladders" },
};
