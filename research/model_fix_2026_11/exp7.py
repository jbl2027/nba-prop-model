"""Exp 7: (a) step 1, widen the simulation (rate uncertainty) and drop the old recal map: info at book lines;
(b) M7 shadow distributions in the same recipe (live dates 11/8-11/17)."""
import contextlib, io, json
from core import *
from scipy.special import logit, expit
from lr import logit_fit
import simrun as S, strat as T
P, D, G, L = load()
x = S.inputs(P, D)
M = T.M[T.M.fair_am.notna()].reset_index(drop=True)
cl = lambda v: logit(np.clip(np.asarray(v, float), 0.02, 0.98))
M["lf"] = cl(M.fair_am); M["y"] = (M.result == "over").astype(float)
sb_mask = (~M.is_dfs & (M.result != "push")).to_numpy()
w = (1 / M[sb_mask].groupby(["game_id", "player_key", "market"]).book.transform("count")).to_numpy()
ll = lambda y, q: -np.mean(y * np.log(q) + (1 - y) * np.log(1 - q))
def score(lab, simp):
    d = cl(simp) - M.lf.to_numpy()
    s = M[sb_mask].assign(d=d[sb_mask], w=w)
    s = s[np.isfinite(s.d)]
    s["dc"] = s.d - s.groupby("market").d.transform("mean")
    tr, te = s[s.src == "replay"], s[s.src == "live"]
    f = logit_fit(tr.y, tr[["lf", "dc"]], w=tr.w); q = f.predict(te[["lf", "dc"]])
    f0 = logit_fit(tr.y, tr[["lf"]], w=tr.w); q0 = f0.predict(te[["lf"]])
    raw = np.clip(simp[sb_mask][np.isfinite(d[sb_mask])], .02, .98)
    print(f"{lab:34s} raw-sim Brier {np.mean((raw - s.y.to_numpy()) ** 2):.4f}  mean P(over) {raw.mean():.3f}  c {f.params['dc']:.3f} (t {f.params['dc'] / f.bse['dc']:.1f})"
          f"  test LL gain vs market {1e4 * (ll(te.y, q0) - ll(te.y, q)):.1f} bp")
score("V1 champion sim, no recal", M.sim1.to_numpy())
score("V0 champion sim, old recal (live)", M.sim0.to_numpy())
for sd in (0.08, 0.15, 0.25):
    F = S.run(x, rate_sd=sd)
    po, pp = S.p_over(F, x, M[["game_id", "player_key", "market", "line"]])
    score(f"V1 + rate uncertainty sd {sd}", po / np.where(pp < 1, 1 - pp, 1))
# (b) M7 shadow distributions
from dotenv import load_dotenv; load_dotenv(ROOT / ".env")
from nbaprops import db
live_runs = P[P.src == "live"].run_id.unique()
D7 = pd.concat([db.select("projection_dists", "run_id,game_id,player_key,sf_lo,sf_n,sf_off,sf", {"run_id": f"eq.{r}~m7"}) for r in live_runs], ignore_index=True)
D7["game_id"] = D7.game_id.astype(str)
for c in ("sf_lo", "sf_n", "sf_off", "sf"): D7[c] = D7[c].apply(lambda v: json.loads(v) if isinstance(v, str) else list(v))
D7["run_id"] = D7.run_id.str.replace("~m7", "", regex=False)
print("M7 dists", len(D7))
o = M[["game_id", "player_key", "market", "line", "run_id"]].copy()
o = sim_probs(o, D7, prefix="m7_")
M["sim7"] = o.m7_sim_o / np.where(o.m7_push < 1, 1 - o.m7_push, 1)
M["simC"] = M.sim0           # champion as live (stored dists)
# same recipe on live dates only (train = first 5 live days, test = last 5) since M7 has no replay history
lv = M[(M.src == "live") & M.sim7.notna()].copy()
dates = sorted(lv.game_date.unique()); cut = dates[5]
rows = []
for name, col in (("champion", "simC"), ("M7", "sim7")):
    lv["d"] = cl(lv[col]) - lv.lf
    s = lv[~lv.is_dfs & (lv.result != "push")]
    tr = s[s.game_date < cut]; cen = tr.groupby("market").d.mean()
    lv["dc"] = lv.d - lv.market.map(cen)
    f = logit_fit(tr.y, pd.DataFrame({"lf": tr.lf, "dc": tr.d - tr.market.map(cen)}))
    te = s[s.game_date >= cut]; f0 = logit_fit(tr.y, tr[["lf"]])
    gain = 1e4 * (ll(te.y, f0.predict(te[["lf"]])) - ll(te.y, f.predict(pd.DataFrame({"lf": te.lf, "dc": te.d - te.market.map(cen)}))))
    print(f"{name}: lean (mean gap) {lv.d.mean():.3f}, c {f.params['dc']:.3f} (t {f.params['dc'] / f.bse['dc']:.1f}), test LL gain {gain:.1f} bp, Brier raw {np.mean((s[col].clip(.02, .98) - s.y) ** 2):.4f}")
    p = expit(lv.lf + 0.6 * f.params["dc"] * lv.dc)
    b = T.bets(lv, p, rule="ev", thr=0.04, per_player=1, filt=lambda z: z.book != "pinnacle"); b = b[b.game_date >= cut]
    rows.append(T.grade(b, f"{name} recipe, test {cut}+"))
T.table(rows)
