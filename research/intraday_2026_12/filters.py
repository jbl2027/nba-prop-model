import sys, itertools as it
from pathlib import Path
import numpy as np, pandas as pd
SP = Path(sys.argv[1]); pd.set_option("display.width", 250)
A = pd.read_parquet(SP / "alerts.parquet")
S = pd.read_parquet(SP / "snaps.parquet")
A = A[A.res.isin(["win", "loss", "push"])].copy()
A["mtt"] = (A.tip_utc - A.t).dt.total_seconds() / 60
def summ(x, lab):
    if not len(x): print(f"{lab:58s} none"); return
    w, l = (x.res == "win").sum(), (x.res == "loss").sum(); days = A.game_date.nunique()
    c = x.ev_close.dropna()
    # daily units -> t-stat (days as the unit, alerts within a day are not independent)
    du = x.groupby("game_date").profit.sum().reindex(sorted(A.game_date.unique()), fill_value=0)
    print(f"{lab:58s} {w:4d}-{l:4d}  units {x.profit.sum():+6.1f}  ROI {100*x.profit.sum()/len(x):+5.1f}%  beat close {100*(c>0).mean():3.0f}%"
          f"  /day {len(x)/days:5.1f}  +days {int((du>0).sum())}/{days}  t {du.mean()/du.std()*np.sqrt(days):+.1f}")
print("=== sportsbook alerts (11/8-12/4)")
sb = A[A.book != "prizepicks"]
summ(sb, "all")
for lo, hi in ((.03, .05), (.05, .08), (.08, .12), (.12, 1)):
    summ(sb[(sb.fev >= lo) & (sb.fev < hi)], f"EV {lo:.0%}-{hi:.0%}")
pre = sb[sb.mtt >= 30]
summ(pre, "30+ min before tip")
summ(pre[pre.fev >= .05], "30+ min, EV >= 5%")
summ(pre[pre.fev >= .08], "30+ min, EV >= 8%")
same = (sb.next_line == sb.line) & (sb.next_price == sb.price)
summ(sb[sb.next_price.notna()], "CONFIRMED: still flagged at the next pull (any price)")
c2 = sb[sb.next_price.notna()].copy()                      # bet at the NEXT pull's price (alert sent after confirmation)
c2["price2"] = c2.next_price
dec = lambda p: np.where(p < 0, 1 + 100 / -p, 1 + p / 100)
c2["profit"] = np.where(c2.res == "win", dec(c2.price2) - 1, np.where(c2.res == "loss", -1.0, 0.0))
summ(c2, "  confirmed, bet at the second pull's price")
summ(c2[c2.mtt >= 30], "  confirmed, 30+ min before tip")
summ(c2[(c2.mtt >= 30) & (c2.fev >= .05)], "  confirmed, 30+ min, EV >= 5%")
# top N per day by EV (what a notification cap would send), 30+ min before tip
for n in (5, 10, 15):
    y = pre.sort_values("fev", ascending=False).groupby("game_date").head(n)
    summ(y, f"top {n}/day by EV, 30+ min before tip")
print("\n=== PrizePicks")
PPL = S[(S.book == "prizepicks") & S.elig & (S.p_side >= 0.55)]
slips = pd.read_parquet(SP / "pp_slips.parquet")
print("unique slip days", slips.game_date.nunique())
one = slips[~slips["first"]].sort_values("ev", ascending=False).groupby("game_date").head(1)
print(f"best intraday slip per day: n {len(one)}  pred EV {100*one.ev.mean():+.1f}%  ROI {100*one.ret.mean():+.1f}%  cashed {100*(one.ret>0).mean():.0f}%")
fi = slips[~slips["first"]].sort_values("t").groupby("game_date").head(1)
print(f"FIRST intraday slip per day: n {len(fi)}  pred EV {100*fi.ev.mean():+.1f}%  ROI {100*fi.ret.mean():+.1f}%  cashed {100*(fi.ret>0).mean():.0f}%")
pp = A[A.book == "prizepicks"]
for lo in (.55, .57, .60, .63):
    y = pp[np.where(pp.fside == pp.side, pp.p_side, 1 - pp.p_side) >= lo] if False else pp[pp.p_side >= lo]
    print(f"new PP legs p >= {lo:.0%}: {len(y)} legs  hit {100*(y.res=='win').mean():.1f}%  /day {len(y)/A.game_date.nunique():.1f}")
