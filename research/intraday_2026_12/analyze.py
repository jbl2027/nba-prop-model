"""Phase 0 analysis: new intraday edges (first flagged after the morning run) graded at the alert price, next-pull
availability, closing-line value; PrizePicks 5-pick Flex notifications."""
import sys, itertools as it
from pathlib import Path
import numpy as np, pandas as pd
SP = Path(sys.argv[1]); pd.set_option("display.width", 250)
S = pd.read_parquet(SP / "snaps.parquet"); P = pd.read_parquet(SP / "proj.parquet")
D = pd.read_parquet(SP / "dists.parquet").set_index(["run_id", "game_id", "player_key"])
CL = pd.read_parquet(SP / "close.parquet"); L = pd.read_parquet(SP / "lines.parquet", columns=["game_id", "fetched_at"])
SI = {"pts": 1, "reb": 2, "ast": 3, "fg3m": 4, "pra": 8, "pr": 9, "pa": 10, "ra": 11}
ET = "America/New_York"

# ---- actuals
G = pd.read_parquet(SP / "box.parquet")
G = G[~G.did_not_play.fillna(False).astype(bool) & (G["min"].fillna(0) > 0) & ~G.dq_flag.fillna(False).astype(bool)].copy()
G["reb"] = G.oreb + G.dreb
for c, p in {"pra": ("pts", "reb", "ast"), "pr": ("pts", "reb"), "pa": ("pts", "ast"), "ra": ("reb", "ast")}.items(): G[c] = sum(G[q] for q in p)
G["game_id"] = G.game_id.astype(str)
G = pd.concat([G[G.nba_player_id.notna()].assign(player_key=G.nba_player_id.dropna().astype("Int64").astype(str)),
               G[G.espn_player_id.notna()].assign(player_key="e:" + G.espn_player_id.dropna().astype("Int64").astype(str))]).drop_duplicates(["game_id", "player_key"])
ACT = G.melt(id_vars=["game_id", "player_key"], value_vars=list(SI), var_name="market", value_name="actual")

def dec(p): p = np.asarray(p, float); return np.where(p < 0, 1 + 100 / -p, 1 + p / 100)
def imp(p): p = np.asarray(p, float); return np.where(p < 0, -p / (100 - p), 100 / (p + 100))
def surv(run, gid, pk, m, k):
    try: d = D.loc[(run, gid, pk)]
    except KeyError: return np.nan
    s = SI[m]; lo, n, off = d.sf_lo[s], d.sf_n[s], d.sf_off[s]
    return 1.0 if k < lo else 0.0 if k >= lo + n else d.sf[off + k - lo] / 10000.0
def sc_push(run, gid, pk, m, line):
    ko = int(np.floor(line)) + 1; so, sl = surv(run, gid, pk, m, ko), surv(run, gid, pk, m, ko - 1)
    push = (sl - so) if line == np.floor(line) else 0.0
    return (np.nan, push) if (np.isnan(so) or push >= 1) else (min(max(so / (1 - push), .02), .98), push)

def grade(x):
    x = x.merge(ACT, on=["game_id", "player_key", "market"], how="left")
    over = x.fside == "over"
    x["res"] = np.where(x.actual.isna(), "void", np.where(x.actual == x.line, "push",
                np.where((over & (x.actual > x.line)) | (~over & (x.actual < x.line)), "win", "loss")))
    x["price"] = np.where(over, x.over_price, x.under_price)
    x["profit"] = np.where(x.res == "win", dec(x.price) - 1, np.where(x.res == "loss", -1.0, 0.0))
    return x

def clv(x):
    """EV at the alert price under the CLOSING consensus moved to the alert line with the alert run's sim shape."""
    CLs = CL[~CL.book.isin(["prizepicks", "underdog", "fliff"]) & ~CL.suspended.astype(bool) & CL.nv_o.notna()]
    grp = {k: g for k, g in CLs.groupby(["game_id", "player_key", "market"])}
    evs = []
    for r in x.itertuples():
        g = grp.get((r.game_id, r.player_key, r.market))
        if g is None: evs.append(np.nan); continue
        adj = np.nanmean([nv - sc_push(r.run_id, r.game_id, r.player_key, r.market, ln)[0] for nv, ln in zip(g.nv_o, g.line)])
        sc, push = sc_push(r.run_id, r.game_id, r.player_key, r.market, r.line)
        if np.isnan(adj) or np.isnan(sc): evs.append(np.nan); continue
        f = min(max(sc + adj, .02), .98); p = f if r.fside == "over" else 1 - f
        evs.append((1 - push) * (p * dec(r.price) - 1))
    x["ev_close"] = evs
    return x

def summ(x, lab):
    x = x[x.res.isin(["win", "loss", "push"])]
    if not len(x): print(f"{lab:46s} none"); return
    w, l, pu = (x.res == "win").sum(), (x.res == "loss").sum(), (x.res == "push").sum()
    c = x.ev_close.dropna() if "ev_close" in x else pd.Series(dtype=float)
    print(f"{lab:46s} {w:3d}-{l:3d}-{pu:2d}  units {x.profit.sum():+6.1f}  ROI {100*x.profit.sum()/len(x):+5.1f}%  avgEV {100*x.fev.mean():4.1f}%"
          f"  beat close {100*(c>0).mean():3.0f}%  EVclose {100*c.mean():+4.1f}%  /day {len(x)/x.game_date.nunique():4.1f}")

# ---- morning baseline (the record's flag set) and new intraday alerts
morn_t = P[P["mode"] == "morning"].groupby("game_id").asof_utc.max().dt.floor("min")
S["t_m"] = S.game_id.map(morn_t)
F = S[S.flag].copy()
K = ["game_id", "player_key", "market", "fside"]
base = F[F.t == F.t_m]
best_base = base.sort_values("fev", ascending=False).drop_duplicates(K)
bk = set(map(tuple, base[K].values))
later = F[F.t > F.t_m].copy()
later["is_base"] = [tuple(v) in bk for v in later[K].values]
new = later[~later.is_base].sort_values(["t", "fev"], ascending=[True, False]).drop_duplicates(K)   # first appearance, best offer then
print("alerts", len(new), "baseline flags", len(best_base))

# next pull availability: same game's next stored pull time after the alert
pulls = L.assign(t=L.fetched_at.dt.floor("min")).groupby("game_id").t.apply(lambda s: np.array(sorted(s.unique())))
def nxt(r):
    a = pulls.get(r.game_id);
    if a is None: return pd.NaT
    j = np.searchsorted(a, np.datetime64(r.t.tz_convert(None)) if False else a.dtype.type(r.t.value, "ns"), side="right") if False else None
    later_t = [v for v in a if v > r.t]
    return later_t[0] if later_t else pd.NaT
new["t_next"] = [nxt(r) for r in new.itertuples()]
Fi = F.set_index(K + ["book", "t"])
def at_next(r):
    if pd.isna(r.t_next): return np.nan, np.nan
    try: y = Fi.loc[(r.game_id, r.player_key, r.market, r.fside, r.book, r.t_next)]
    except KeyError: return np.nan, np.nan
    if isinstance(y, pd.DataFrame): y = y.iloc[0]
    return y.line, (y.over_price if r.fside == "over" else y.under_price)
nx = [at_next(r) for r in new.itertuples()]
new["next_line"], new["next_price"] = [a for a, b in nx], [b for a, b in nx]
new["mins_to_next"] = (pd.to_datetime(new.t_next, utc=True) - new.t).dt.total_seconds() / 60

new = clv(grade(new)); best_base = clv(grade(best_base))
new["hour"] = new.t.dt.tz_convert(ET).dt.hour
new["is_pp"] = new.book == "prizepicks"
new["proj_changed"] = new["mode"] != "morning"
for nm, df in (("NEW", new), ("BASE", best_base)): df.assign(period=np.where(df.game_date >= "2026-11-19", "live", "bt"))
print("\n=== Morning flags (replayed; the record) vs NEW intraday alerts ===")
for per, lo in (("all 11/8-12/4", "2026-11-08"), ("11/19-12/4 (rule live)", "2026-11-19")):
    summ(best_base[best_base.game_date >= lo], f"MORNING baseline, {per}")
    summ(new[new.game_date >= lo], f"NEW alerts, {per}")
x = new[new.game_date >= "2026-11-08"]
print("\n--- NEW alerts split (11/8-12/4)")
summ(x[x.is_pp], "PrizePicks legs"); summ(x[~x.is_pp], "sportsbooks")
summ(x[x.flag_b], "best tier"); summ(x[~x.flag_b], "edge tier only")
summ(x[x.proj_changed], "after a projection update (pre-tip run)"); summ(x[~x.proj_changed], "odds move only (morning projection)")
for lo, hi in ((0, 12), (12, 15), (15, 17), (17, 19), (19, 24)):
    summ(x[(x.hour >= lo) & (x.hour < hi)], f"alert {lo:02d}:00-{hi:02d}:00 ET")
mt = (x.tip_utc - x.t).dt.total_seconds() / 60
for lo, hi in ((0, 30), (30, 90), (90, 240), (240, 2000)):
    summ(x[(mt >= lo) & (mt < hi)], f"{lo}-{hi} min before tip")
sb = x[~x.is_pp]
print("\n--- sportsbook alerts: still there at the next pull?")
same = (sb.next_line == sb.line) & (sb.next_price == sb.price)
print(f"next pull median {sb.mins_to_next.median():.0f} min later; same line+price still flagged {100*same.mean():.0f}%,"
      f" still flagged at a worse/other price {100*(sb.next_price.notna() & ~same).mean():.0f}%, gone {100*sb.next_price.isna().mean():.0f}%")
summ(sb[same], "  alerts still there next pull"); summ(sb[~same], "  alerts gone / moved by next pull")
x.to_parquet(SP / "alerts.parquet"); best_base.to_parquet(SP / "base.parquet")

# ---- PrizePicks 5-pick Flex notifications
FLEX5 = {5: 10, 4: 2, 3: 0.4}; FLEX = {3: {3: 2.25, 2: 1.25}, 4: {4: 5, 3: 1.5}, 5: FLEX5, 6: {6: 25, 5: 2, 4: 0.4}}
def ev5(ps):
    t = 0.0
    for o in it.product([0, 1], repeat=5):
        t += np.prod([q if b else 1 - q for q, b in zip(ps, o)]) * FLEX5.get(sum(o), 0)
    return t - 1
def pick5(day):
    day = day.sort_values("p_side", ascending=False).drop_duplicates("player_key")
    out = []
    for r in day.itertuples():
        if any(o.team == r.team and o.market == r.market == "pts" and o.side == r.side == "over" for o in out): continue
        out.append(r)
        if len(out) == 5: break
    return out if len(out) == 5 and len({o.team for o in out}) >= 2 else []
PPL = S[(S.book == "prizepicks") & S.elig & (S.p_side >= 0.55)].copy()
PPL["fside"] = PPL.side
PPL = grade(PPL.drop(columns=[c for c in ["price"] if c in PPL]))
res_map = {(r.game_id, r.player_key, r.market, r.fside, r.line): r.res for r in PPL.itertuples()}
def slip_ret(legs):
    rs = [res_map[(o.game_id, o.player_key, o.market, o.side, o.line)] for o in legs]
    live = [r for r in rs if r in ("win", "loss")]
    n = len(live)
    if n < 3: return 0.0                        # refund (PrizePicks rebooks smaller; < 3 legs -> refund)
    return FLEX[n].get(sum(r == "win" for r in live), 0) - 1
rows = []
for day, Dd in PPL.groupby("game_date"):
    sent = []
    first_morn = Dd.t_m.min() if "t_m" in Dd else None
    for t, Dt in Dd.groupby("t"):
        Dt = Dt[Dt.tip_utc > t]
        legs = pick5(Dt)
        if not legs: continue
        ids = frozenset((o.player_key, o.market, o.side) for o in legs)
        e = ev5([o.p_side for o in legs])
        kind = "morning" if (not sent and t <= Dd.t_m.min() + pd.Timedelta(minutes=1)) else "intraday"
        if all(len(ids - s) >= 2 for s in sent):
            sent.append(ids)
            rows.append({"game_date": day, "t": t, "kind": kind if sent and len(sent) > 1 or kind == "morning" else "intraday", "first": len(sent) == 1,
                         "ev": e, "ret": slip_ret(legs), "mean_p": np.mean([o.p_side for o in legs])})
R = pd.DataFrame(rows)
print("\n=== PrizePicks 5-pick Flex notifications (new slip = 2+ legs different from every slip already sent that day) ===")
for lab, m in (("first slip of the day", R["first"]), ("later slips (intraday)", ~R["first"]), ("all slips", R.ev > -9),
               ("all slips with EV >= 10%", R.ev >= 0.10), ("all slips with EV >= 20%", R.ev >= 0.20)):
    y = R[m]
    if len(y): print(f"{lab:30s} slips {len(y):3d}  /day {len(y)/R.game_date.nunique():.1f}  pred EV {100*y.ev.mean():+5.1f}%  real ROI {100*y.ret.mean():+6.1f}%  "
                     f"(se {100*y.ret.std()/np.sqrt(len(y)):.0f}%)  cashed {100*(y.ret>0).mean():.0f}%")
R.to_parquet(SP / "pp_slips.parquet")
pl = PPL[PPL.res.isin(["win", "loss"])].sort_values("t").drop_duplicates(["game_id", "player_key", "market", "fside"])
pl["after_morning"] = pl.t > pl.t_m
for lab, y in (("PP legs first seen by the morning run", pl[~pl.after_morning]), ("PP legs first seen later in the day", pl[pl.after_morning])):
    print(f"{lab:40s} legs {len(y):4d}  hit {100*(y.res=='win').mean():.1f}%  (break-even 54.25%)")
