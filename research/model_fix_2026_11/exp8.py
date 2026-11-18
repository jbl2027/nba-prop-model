"""Clean CLV check (same book, same line at close, no shape shift) + period split for the chosen rule and the live rule."""
from core import *
import strat as T
for name in ("bets_pick", "bets_live"):
    b = pd.read_parquet(HERE / f"{name}.parquet")
    pay = np.where(b.side == "over", b.pay_o, b.pay_u)
    same = b.c_line.notna() & (b.c_line == b.line) & ~b.book.isin(DFS)
    nvc = np.where(b.side == "over", b.c_nv, 1 - b.c_nv)
    ev_same = nvc * (1 + pay) - 1
    moved_our_way = np.where(b.side == "over", b.c_line < b.line, b.c_line > b.line)
    moved_against = np.where(b.side == "over", b.c_line > b.line, b.c_line < b.line)
    print(f"\n{name}: bets {len(b)}; same-book close at same line: {same.sum()} -> EV vs that close {100*np.nanmean(ev_same[same]):+.2f}%, "
          f"price moved our way {100*np.mean((nvc > np.where(b.side=='over', b.nv_o, 1-b.nv_o))[same]):.1f}%")
    has = b.c_line.notna() & ~b.book.isin(DFS)
    print(f"   same book line moved our way {100*moved_our_way[has].mean():.1f}%, against {100*moved_against[has].mean():.1f}%, of {has.sum()}")
    for per, g in b.groupby("src"): print("  ", T.grade(g, per))
