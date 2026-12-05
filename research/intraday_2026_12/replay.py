"""Phase 0 replay: the live v2 edge rule (sql/007 edge_calc + sql/042 params) at EVERY stored odds pull, slate-wide.
At time t: each key's latest prop_lines row <= t, each player's latest live projection (asof <= t) and its distribution.
Writes snaps.parquet (every flagged offer at every pull + PrizePicks legs at p >= 55%) and close.parquet (closing fair)."""
import sys, json
from pathlib import Path
import numpy as np, pandas as pd
SP = Path(sys.argv[1])
MK = ["pts", "reb", "ast", "fg3m", "pra", "pr", "pa", "ra"]
SI = {"pts": 1, "reb": 2, "ast": 3, "fg3m": 4, "pra": 8, "pr": 9, "pa": 10, "ra": 11}   # 0-based index in STATS order
NOT_CONS = {"prizepicks", "underdog", "fliff"}
prm = json.load(open(SP / "params.json"))
cfg = prm["config"][0]; CEN = {r["market"]: float(r["center"]) for r in prm["centers"]}
C, ESH, EMIN, BSH, BMIN = float(cfg["c_fit"]), float(cfg["edge_shrink"]), float(cfg["edge_ev_min"]), float(cfg["best_shrink"]), float(cfg["best_ev_min"])
print("params", C, ESH, EMIN, BSH, BMIN, CEN)

P = pd.read_parquet(SP / "proj.parquet")
D = pd.read_parquet(SP / "dists.parquet").set_index(["run_id", "game_id", "player_key"])
L = pd.read_parquet(SP / "lines.parquet")
L = L[L.market.isin(MK) & L.player_key.notna()].copy()
pp = L.book == "prizepicks"
L.loc[pp, "over_price"] = -119; L.loc[pp, "under_price"] = -119
tips = P.groupby("game_id").tip_utc.first()
L = L.merge(tips.rename("tip_utc"), left_on="game_id", right_index=True)
L = L[L.fetched_at < L.tip_utc]
gd = P.groupby("game_id").game_date.first()
L["game_date"] = L.game_id.map(gd)
L["t"] = L.fetched_at.dt.floor("min")

def imp(p): return np.where(p < 0, -p / (100 - p), 100 / (p + 100))
def dec(p): return np.where(p < 0, 1 + 100 / -p, 1 + p / 100)

def surv(run, gid, pk, market, k):
    try: d = D.loc[(run, gid, pk)]
    except KeyError: return np.nan
    s = SI[market]; lo, n, off = d.sf_lo[s], d.sf_n[s], d.sf_off[s]
    if k < lo: return 1.0
    if k >= lo + n: return 0.0
    return d.sf[off + k - lo] / 10000.0

_cache = {}
def sim(run, gid, pk, market, line):
    key = (run, gid, pk, market, line)
    if key not in _cache:
        ko = int(np.floor(line)) + 1
        so, sl = surv(run, gid, pk, market, ko), surv(run, gid, pk, market, ko - 1)
        push = (sl - so) if line == np.floor(line) else 0.0
        sc = np.nan if (np.isnan(so) or push >= 1) else min(max(so / (1 - push), 0.02), 0.98)
        _cache[key] = (sc, push)
    return _cache[key]

def v2(x):
    """x: one row per (game, book, market, propline_player_id) with run_id. Adds v2 columns + flags (edge_calc math)."""
    if x.empty: return x
    sp = np.array([sim(r.run_id, r.game_id, r.player_key, r.market, r.line) for r in x[["run_id", "game_id", "player_key", "market", "line"]].itertuples()], float).reshape(-1, 2)
    x = x.assign(sc=sp[:, 0], push=sp[:, 1])
    io, iu = imp(x.over_price.to_numpy(float)), imp(x.under_price.to_numpy(float))
    two = x.over_price.notna() & x.under_price.notna()
    x["nv_o"] = np.where(two, io / (io + iu), np.nan)
    x["dec_o"], x["dec_u"] = dec(x.over_price.fillna(-110).to_numpy(float)), dec(x.under_price.fillna(-110).to_numpy(float))
    cons = ~x.book.isin(NOT_CONS) & ~x.suspended.astype(bool) & x.nv_o.notna() & x.sc.notna()
    x["adj_i"] = np.where(cons, x.nv_o - x.sc, np.nan)
    K = ["game_id", "player_key", "market"]
    x["adj"] = x.groupby(K).adj_i.transform("mean")
    x["fair"] = np.clip(x.sc + x.adj, 0.02, 0.98)
    lf = np.log(x.fair / (1 - x.fair)); dc = np.log(x.sc / (1 - x.sc)) - lf - x.market.map(CEN).fillna(0)
    x["pe"] = 1 / (1 + np.exp(-(lf + C * ESH * dc))); x["pb"] = 1 / (1 + np.exp(-(lf + C * BSH * dc)))
    q = 1 - x.push
    evo, evu = q * (x.pe * x.dec_o - 1), q * ((1 - x.pe) * x.dec_u - 1)
    bvo, bvu = q * (x.pb * x.dec_o - 1), q * ((1 - x.pb) * x.dec_u - 1)
    x["side"] = np.where(evo >= evu, "over", "under"); x["ev"] = np.maximum(evo, evu)
    x["side_b"] = np.where(bvo >= bvu, "over", "under"); x["ev_b"] = np.maximum(bvo, bvu)
    x["elig"] = x.pe.notna() & two & ~x.book.isin({"pinnacle", "fliff"}) & ~x.suspended.astype(bool)
    x["prop_ev"] = x.ev.where(x.elig).groupby([x[k] for k in K]).transform("max")
    x["prop_evb"] = x.ev_b.where(x.elig).groupby([x[k] for k in K]).transform("max")
    rk = lambda col: x.groupby(["game_id", "player_key"])[col].rank(method="dense", ascending=False, na_option="bottom")
    # dense rank by prop EV with market as tie-break ~ rank of the prop among the player's props
    pe_rank = x.drop_duplicates(K)[K + ["prop_ev", "prop_evb"]].copy()
    pe_rank = pe_rank.sort_values(["prop_ev", "market"], ascending=[False, True])
    top_e = pe_rank.dropna(subset=["prop_ev"]).drop_duplicates(["game_id", "player_key"])[K].assign(top_e=True)
    pe_rank = pe_rank.sort_values(["prop_evb", "market"], ascending=[False, True])
    top_b = pe_rank.dropna(subset=["prop_evb"]).drop_duplicates(["game_id", "player_key"])[K].assign(top_b=True)
    x = x.merge(top_e, on=K, how="left").merge(top_b, on=K, how="left")
    x["flag_e"] = x.elig & (x.ev >= EMIN) & x.top_e.fillna(False).astype(bool)
    x["flag_b"] = x.elig & (x.ev_b >= BMIN) & x.top_b.fillna(False).astype(bool)
    x["flag"] = x.flag_e | x.flag_b
    x["fside"] = np.where(x.flag_b & ~x.flag_e, x.side_b, x.side)
    x["fev"] = np.where(x.flag_b & ~x.flag_e, x.ev_b, x.ev)
    x["p_side"] = np.where(x.side == "over", x.pe, 1 - x.pe)    # PrizePicks leg probability (optimizer: edge tier p)
    return x

out, closes = [], []
Pp = P.sort_values("asof_utc")
for day, Ld in L.groupby("game_date"):
    Pd = Pp[Pp.game_date == day]
    times = sorted(Ld.t.unique())
    # morning run as-of times per game = the morning baseline snapshot (lines <= asof, morning projection)
    morn = Pd[Pd["mode"] == "morning"].groupby("game_id").asof_utc.max()
    extra = sorted(set(morn.dt.floor("min") if len(morn) else []))
    for t in sorted(set(times) | set(pd.to_datetime(extra, utc=True))):
        st = Ld[Ld.fetched_at <= t + pd.Timedelta(seconds=59)]
        st = st[st.tip_utc > t]
        if st.empty: continue
        st = st.sort_values("fetched_at").drop_duplicates(["game_id", "book", "market", "propline_player_id"], keep="last")
        pr = Pd[Pd.asof_utc <= t + pd.Timedelta(seconds=59)].drop_duplicates(["game_id", "player_key"], keep="last")
        x = st.merge(pr[["game_id", "player_key", "run_id", "mode", "asof_utc", "team", "p_play", "confidence", "injury_status"]], on=["game_id", "player_key"])
        if x.empty: continue
        x = v2(x)
        keep = x.flag | ((x.book == "prizepicks") & x.elig & (x.p_side >= 0.55))
        cols = ["game_date", "game_id", "tip_utc", "player_key", "team", "market", "book", "line", "over_price", "under_price", "run_id", "mode", "p_play",
                "confidence", "injury_status", "fair", "pe", "pb", "push", "side", "ev", "flag", "flag_e", "flag_b", "fside", "fev", "p_side", "elig"]
        out.append(x.loc[keep, cols].assign(t=t))
    print(day, len(times), "pulls", sum(len(o) for o in out), flush=True)
    # closing state per game: last row per key before tip (closing snapshot), with the latest projection before tip
    cl = Ld.sort_values("fetched_at").drop_duplicates(["game_id", "book", "market", "propline_player_id"], keep="last")
    prc = Pd.drop_duplicates(["game_id", "player_key"], keep="last")
    cx = cl.merge(prc[["game_id", "player_key", "run_id"]], on=["game_id", "player_key"])
    io, iu = imp(cx.over_price.to_numpy(float)), imp(cx.under_price.to_numpy(float))
    cx["nv_o"] = np.where(cx.over_price.notna() & cx.under_price.notna(), io / (io + iu), np.nan)
    closes.append(cx[["game_id", "player_key", "market", "book", "line", "nv_o", "suspended", "run_id"]])

S = pd.concat(out, ignore_index=True); S.to_parquet(SP / "snaps.parquet")
pd.concat(closes, ignore_index=True).to_parquet(SP / "close.parquet")
print("rows", len(S), "flagged", int(S.flag.sum()))
