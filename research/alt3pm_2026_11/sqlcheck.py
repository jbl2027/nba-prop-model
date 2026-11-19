"""Re-run the r1 rule in Python at 10:30 ET (the SQL's log time) instead of the morning as-of, to compare with sql/047's dry run."""
from pathlib import Path
import numpy as np, pandas as pd
from scipy.special import logit, expit
HERE = Path(__file__).parent
P = pd.read_parquet(HERE / "proj.parquet"); L = pd.read_parquet(HERE / "lines.parquet"); A = pd.read_parquet(HERE / "alts.parquet")
imp = lambda p: np.where(p < 0, -p / (100 - p), 100 / (p + 100))
cl = lambda v: logit(np.clip(np.asarray(v, float), 0.005, 0.995))
key = ["game_id", "player_key"]
for day in ["2026-11-13", "2026-11-14", "2026-11-15", "2026-11-16", "2026-11-17"]:
    now = pd.Timestamp(f"{day} 15:30", tz="UTC")
    p = P[(P.game_date == day) & (P.tip_utc > now) & (P.p_play >= 0.9) & (P.confidence != "low")]
    S = p.set_index(key)["S"]
    m = L[L.game_id.isin(p.game_id) & (L.fetched_at <= now)].sort_values("fetched_at").drop_duplicates(key + ["book"], keep="last")
    m = m[~m.suspended.astype(bool) & ~m.book.isin(["prizepicks", "underdog"]) & m.over_price.notna() & m.under_price.notna()
          & (m.over_price.abs() <= 2000) & (m.under_price.abs() <= 2000)]
    m = m[m.set_index(key).index.isin(S.index)]
    io, iu = imp(m.over_price), imp(m.under_price)
    m = m.assign(d=[cl(a / (a + b)) - cl(S[(g, k)][int(np.floor(l)) + 1]) for a, b, g, k, l in zip(io, iu, m.game_id, m.player_key, m.line)])
    delta = m.groupby(key).d.mean()
    a = A[A.game_id.isin(p.game_id) & (A.fetched_at <= now)].sort_values("fetched_at")
    a = a.drop_duplicates(["game_id", "book", "player_key", "kind", "line"], keep="last")
    a = a[~a.suspended.astype(bool) & ~a.book.isin(["prizepicks", "underdog"]) & a.over_price.notna() & (a.over_price.abs() <= 2000)]
    a = a.assign(rung=np.round(a.line + 0.5).astype(int))
    a["nb"] = a.groupby(key + ["rung"]).book.transform("nunique")
    b = a.sort_values("over_price", ascending=False).drop_duplicates(key + ["rung"])
    b = b[b.set_index(key).index.isin(delta.index)]
    sim = np.array([S[(g, k)][r] if r < 16 else 0.0 for g, k, r in zip(b.game_id, b.player_key, b.rung)])
    fair = expit(cl(sim) + delta.reindex(pd.MultiIndex.from_frame(b[key])).to_numpy())
    pay = np.where(b.over_price > 0, b.over_price / 100, 100 / -b.over_price)
    ok = (b.nb >= 2) & (b.over_price <= 600) & (fair * (1 + pay) - 1 >= 0)
    print(day, int(ok.sum()))
