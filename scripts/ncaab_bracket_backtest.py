"""March Madness bracket backtest (user 2026-11-28): our NCAAB model's bracket in ESPN Tournament Challenge, as a
percentile of the public's brackets.

Model: the live M4 ratings (reference/ncaab_rules.json "ratings"), walked point in time and frozen the day before the
Round of 64 (First Four results included, like a real bracket locked Thursday). Win probability for any neutral-court
pairing = Phi(ratings margin / sigma), sigma = sd(margin - ratings margin) in Feb-Mar 2019-22 (pre-test seasons).
The LightGBM residual layer is not used: it needs game features (travel, rest) that hypothetical later-round games lack.
Ratings params were tuned on 2020-22 seasons, so 2023-26 are fully out of sample.

Public: ESPN "Who Picked Whom" per round (2023-26: ESPN's gambit API, ~20M brackets each, exact counts; 2019 / 2022:
archived whopickedwhom pages, 0.1% precision; 2021's archived page has no table; 2020 no tournament).
Public brackets are simulated from those rates top-down (champion, then each earlier slot from the teams' residual
pick share), which reproduces every round's pick rate exactly. Percentile = share of public brackets that scored lower
(ties count half). ESPN scoring 10-20-40-80-160-320.

    python -m scripts.ncaab_bracket_backtest  -> reports/ncaab_bracket_backtest.md
"""
from __future__ import annotations

import difflib
import json
import re
import time
import unicodedata
from pathlib import Path

import numpy as np
import pandas as pd
import requests
from scipy.stats import norm

from nbaprops.ncaab import ratings

ROOT = Path(__file__).resolve().parents[1]
RAW = ROOT / "data" / "raw" / "ncaab"
CACHE = RAW / "bracket"
YEARS = [2019, 2022, 2023, 2024, 2025, 2026]
GAMBIT = "https://gambit-api.fantasy.espn.com/apis/v1/challenges/tournament-challenge-bracket-{y}?scoringPeriodId={r}"
WPW = {2019: "20190330221556id_/http://fantasy.espn.com/tournament-challenge-bracket/2019/en/whopickedwhom",
       2022: "20220403034947id_/https://fantasy.espn.com/tournament-challenge-bracket/2022/en/whopickedwhom"}
SEED_ORDER = [1, 16, 8, 9, 5, 12, 4, 13, 6, 11, 3, 14, 7, 10, 2, 15]
POINTS = np.array([10, 20, 40, 80, 160, 320])
ROUND_KEY = [("1st round", 1), ("first round", 1), ("2nd round", 2), ("second round", 2), ("sweet 16", 3),
             ("elite 8", 4), ("elite eight", 4), ("final four", 5), ("national championship", 6)]
N_SIM = 200_000


def get(url: str, path: Path) -> Path:
    if not path.exists():
        path.parent.mkdir(parents=True, exist_ok=True)
        r = requests.get(url, headers={"User-Agent": "Mozilla/5.0"}, timeout=90)
        r.raise_for_status()
        path.write_bytes(r.content)
        time.sleep(1)
    return path


# ---------------------------------------------------------------- tournament games + results (our ESPN schedules)
def tourney(y: int) -> pd.DataFrame:
    s = pd.read_parquet(RAW / f"mbb_schedule_{y}.parquet")
    s = s[s.tournament_id == 22].copy()
    h = s.notes_headline.str.lower()
    s["rnd"] = 0
    for k, r in ROUND_KEY:
        s.loc[h.str.contains(k, regex=False) & (s.rnd == 0), "rnd"] = r
    s["region"] = h.str.extract(r"- (\w+) region")[0]
    s = s[s.rnd > 0]
    s["winner"] = np.where(s.home_score.astype(float) > s.away_score.astype(float), s.home_id, s.away_id).astype(int)
    s[["home_id", "away_id"]] = s[["home_id", "away_id"]].astype(int)
    assert s.groupby("rnd").size().tolist() == [32, 16, 8, 4, 2, 1], (y, s.groupby("rnd").size())
    return s


def norm_name(x: str) -> str:
    x = unicodedata.normalize("NFKD", x).encode("ascii", "ignore").decode().lower()
    x = x.replace("&amp;", "&").replace("saint", "st").replace("state", "st").replace(".", "").replace("'", "")
    return re.sub(r"[^a-z0-9]", "", x)


# ---------------------------------------------------------------- ESPN public picks -> bracket order + pick rates
def espn_gambit(y: int):
    props = {r: json.loads(get(GAMBIT.format(y=y, r=r), CACHE / f"{y}_{r}.json").read_text())["propositions"]
             for r in range(1, 7)}
    info, pct = {}, {r: {} for r in range(1, 7)}
    for r, ps in props.items():
        for p in ps:
            cnt = {}
            for o in p["possibleOutcomes"]:
                m = {d["type"]: d["value"] for d in o["mappings"]}
                tid = int(m["COMPETITOR_ID"])
                cnt[tid] = sum(c["count"] for c in o.get("choiceCounters", []))
                info.setdefault(tid, {"name": o["name"], "seed": int(o["regionSeed"]), "region": int(o["regionId"])})
            tot = sum(cnt.values())
            for t, c in cnt.items():
                pct[r][t] = c / tot
    ff = [sorted({info[int({d["type"]: d["value"] for d in o["mappings"]}["COMPETITOR_ID"])]["region"]
                  for o in p["possibleOutcomes"]}) for p in sorted(props[5], key=lambda p: p["displayOrder"])]
    regions = ff[0] + ff[1]
    by = {(v["region"], v["seed"]): t for t, v in info.items()}
    order = [by[(rg, sd)] for rg in regions for sd in SEED_ORDER]
    names = {t: v["name"] for t, v in info.items()}
    seeds = {t: v["seed"] for t, v in info.items()}
    n_entries = sum(pct_count(props[6]))
    return order, pct, names, seeds, n_entries


def pct_count(ps):
    return [c["count"] for p in ps for o in p["possibleOutcomes"] for c in o.get("choiceCounters", [])]


def espn_wpw(y: int, t: pd.DataFrame):
    h = get("http://web.archive.org/web/" + WPW[y], CACHE / f"wpw_{y}.html").read_text(encoding="utf-8", errors="ignore")
    cells = re.findall(r'<td class="seed\d+_round(\d)"><span class="seed">(\d+)</span><span class="teamName">(.*?)</span>'
                       r'.*?<span class="percentage">([\d.]+)%', h)
    r1 = t[t.rnd == 1]
    teams = pd.concat([r1[["home_id", "home_location", "home_short_display_name", "home_display_name", "region"]]
                       .set_axis(["id", "loc", "short", "disp", "region"], axis=1),
                       r1[["away_id", "away_location", "away_short_display_name", "away_display_name", "region"]]
                       .set_axis(["id", "loc", "short", "disp", "region"], axis=1)])
    keys = {}
    for row in teams.itertuples():
        for k in (row.loc, row.short, row.disp):
            keys.setdefault(norm_name(str(k)), set()).add(row.id)
    seeds, names, pct = {}, {}, {r: {} for r in range(1, 7)}
    found = {}
    for rnd, seed, name, p in cells:
        if (name, seed) in found:
            continue
        k = norm_name(name)
        ids = keys.get(k) or {i for kk, v in keys.items() for i in v if kk.startswith(k) or k.startswith(kk)}
        if len(ids) == 1:
            found[(name, seed)] = ids.pop()
    for (name, seed), i in found.items():
        seeds[i] = int(seed); names[i] = name
    for row in r1.itertuples():                                     # seed of an unmatched team = 17 - its opponent's
        for x, o in ((row.home_id, row.away_id), (row.away_id, row.home_id)):
            if x not in seeds and o in seeds:
                seeds[x] = 17 - seeds[o]
    left = {(n, sd) for _, sd, n, _ in cells} - set(found)
    unmatched = set(left)
    for name, seed in left:                                         # abbreviations ("F. Dickinson"): closest same-seed team
        cand = [i for i, sd in seeds.items() if sd == int(seed) and i not in names]
        if cand:
            lab = lambda i: teams.loc[teams.id == i, "loc"].iloc[0]
            i = max(cand, key=lambda i: difflib.SequenceMatcher(None, norm_name(name), norm_name(lab(i))).ratio())
            found[(name, seed)] = i; names[i] = name; unmatched.discard((name, seed))
    for rnd, seed, name, p in cells:
        if (name, seed) in found:
            pct[int(rnd) + 1][found[(name, seed)]] = float(p) / 100
    assert len(seeds) == 64, (y, len(seeds), unmatched)
    for r in pct:
        miss = [i for i in seeds if i not in pct[r]]
        if miss:
            raise SystemExit(f"{y}: no pick rate for {[names[i] for i in miss]} round {r} (unmatched {unmatched})")
    reg = dict(zip(teams.id, teams.region))
    ffg = t[t.rnd == 5]
    ff = [sorted({reg[g.home_id], reg[g.away_id]}) for g in ffg.itertuples()]
    regions = ff[0] + ff[1]
    by = {(reg[i], s): i for i, s in seeds.items()}
    order = [by[(rg, sd)] for rg in regions for sd in SEED_ORDER]
    for r in pct:                                                   # 0.1% rounding: renormalize per game block
        size = 2 ** r
        for g in range(64 // size):
            blk = order[g * size:(g + 1) * size]; s = sum(pct[r][i] for i in blk)
            for i in blk:
                pct[r][i] /= s
    return order, pct, names, seeds, None


# ---------------------------------------------------------------- model probabilities
def model_probs(y: int, order: list[int], t: pd.DataFrame, sigma: float):
    rules = json.loads((ROOT / "reference" / "ncaab_rules.json").read_text())
    p = ratings.Params(**rules["ratings"])
    g = pd.read_parquet(ROOT / "data" / "ncaab" / "games_model.parquet")
    g = g[g.d1]
    cut = str(t[t.rnd == 1].game_date.min())[:10]
    prev = None
    for s in sorted(g.season.unique()):
        if s > y:
            break
        gs = g[g.season == s]
        if s == y:
            _, end = ratings.season_walk(gs[gs.game_date < cut], prev, p)
        else:
            _, prev = ratings.season_walk(gs, prev, p)
    O, D, P = ({int(k): v for k, v in end[x].items()} for x in ("O", "D", "P"))
    miss = [i for i in order if i not in O]
    assert not miss, (y, miss)
    eff = lambda a, b: end["mu"] + O[a] - D[b]
    n = len(order)
    W = np.zeros((n, n))
    for i, a in enumerate(order):
        for j, b in enumerate(order):
            if i != j:
                poss = end["mu_p"] + P.get(a, 0) + P.get(b, 0)
                W[i, j] = norm.cdf(poss * (eff(a, b) - eff(b, a)) / 100 / sigma)
    net = {a: O[a] + D[a] for a in order}
    return W, net


def reach(W: np.ndarray) -> np.ndarray:
    """R[r, i] = P(team at position i wins its round-r game), r = 0..5 (R64 .. title)."""
    n = W.shape[0]
    R = np.zeros((6, n)); prev = np.ones(n)
    for r in range(6):
        size = 2 ** (r + 1); half = size // 2
        for i in range(n):
            b0 = (i // size) * size
            opp = range(b0 + half, b0 + size) if i - b0 < half else range(b0, b0 + half)
            R[r, i] = prev[i] * sum(prev[j] * W[i, j] for j in opp)
        prev = R[r]
    return R


# ---------------------------------------------------------------- brackets (picks = list per round of positions)
def best_ev(R: np.ndarray) -> list[list[int]]:
    """Exact max expected ESPN points: V(node, i) = pts x P(i wins node) + V(child of i, i) + best other child."""
    n = R.shape[1]
    V = [dict() for _ in range(6)]; choice = [dict() for _ in range(6)]
    for r in range(6):
        size = 2 ** (r + 1); half = size // 2
        for g in range(n // size):
            b0 = g * size
            for i in range(b0, b0 + size):
                own = V[r - 1][i] if r else 0.0
                if r:
                    oth = range(b0 + half, b0 + size) if i < b0 + half else range(b0, b0 + half)
                    best = max(oth, key=lambda j: V[r - 1][j]); own += V[r - 1][best]; choice[r][i] = best
                V[r][i] = POINTS[r] * R[r, i] + own
    picks = [[] for _ in range(6)]

    def fill(r, i):
        picks[r].append(i)
        if r:
            fill(r - 1, i); fill(r - 1, choice[r][i])
    fill(5, max(range(n), key=lambda i: V[5][i]))
    return [sorted(p) for p in picks]


def forward(better) -> list[list[int]]:
    alive = list(range(64)); picks = []
    for r in range(6):
        nxt = [a if better(a, b) else b for a, b in zip(alive[::2], alive[1::2])]
        picks.append(nxt); alive = nxt
    return picks


def consensus(order, pct) -> list[list[int]]:
    """The crowd's bracket: most-picked champion, then each earlier slot's most-picked team (forced when it holds a later pick)."""
    picks = [[] for _ in range(6)]
    w = {5: max(range(64), key=lambda i: pct[6][order[i]])}
    sel = {(5, 0): w[5]}
    for r in range(4, -1, -1):
        size = 2 ** (r + 1)
        for g in range(64 // size):
            par = sel[(r + 1, g // 2)]
            blk = range(g * size, (g + 1) * size)
            sel[(r, g)] = par if par in blk else max(blk, key=lambda i: pct[r + 1][order[i]])
    for (r, g), i in sel.items():
        picks[r].append(i)
    return [sorted(p) for p in picks]


def score(picks, actual) -> tuple[int, list[int]]:
    hits = [len(set(p) & actual[r]) for r, p in enumerate(picks)]
    return int(sum(h * POINTS[r] for r, h in enumerate(hits))), hits


def simulate_public(order, pct, actual, n=N_SIM, seed=7) -> np.ndarray:
    rng = np.random.default_rng(seed)
    A = [np.array([pct[r + 1][t] for t in order]) for r in range(6)]
    win = {}                                                     # (r, g) -> positions picked, shape n
    p6 = A[5] / A[5].sum()
    win[(5, 0)] = rng.choice(64, size=n, p=p6)
    for r in range(4, -1, -1):
        size = 2 ** (r + 1)
        for g in range(64 // size):
            blk = np.arange(g * size, (g + 1) * size)
            par = win[(r + 1, g // 2)]
            forced = (par >= blk[0]) & (par <= blk[-1])
            res = np.clip(A[r][blk] - A[r + 1][blk], 0, None)
            res = res / res.sum() if res.sum() > 0 else np.full(len(blk), 1 / len(blk))
            draw = rng.choice(blk, size=n, p=res)
            win[(r, g)] = np.where(forced, par, draw)
    pts = np.zeros(n)
    for (r, g), w in win.items():
        pts += POINTS[r] * np.isin(w, list(actual[r]))
    return pts


def pctile(x: float, dist: np.ndarray) -> float:
    return 100 * ((dist < x).mean() + 0.5 * (dist == x).mean())


def main() -> None:
    m1 = pd.read_parquet(ROOT / "data" / "ncaab" / "m1_preds.parquet")
    m1 = m1[(m1.season <= 2022) & m1.game_date.astype(str).str[5:7].isin(["02", "03"])]
    sigma = float((m1.margin - m1.pred_margin).std())
    rows, detail, games = [], [], []
    for y in YEARS:
        t = tourney(y)
        order, pct, names, seeds, n_entries = espn_gambit(y) if y >= 2023 else espn_wpw(y, t)
        pos = {tid: i for i, tid in enumerate(order)}
        # bracket check: every actual game pairs the right blocks
        for gm in t.itertuples():
            a, b = pos[gm.home_id], pos[gm.away_id]
            assert a // 2 ** gm.rnd == b // 2 ** gm.rnd and a // 2 ** (gm.rnd - 1) != b // 2 ** (gm.rnd - 1), (y, gm.notes_headline)
        actual = [set(pos[w] for w in t[t.rnd == r + 1].winner) for r in range(6)]
        W, net = model_probs(y, order, t, sigma)
        R = reach(W)
        champ_tid = t[t.rnd == 6].winner.iloc[0]
        brackets = {
            "Model (max expected points)": best_ev(R),
            "Model (favorite every game)": forward(lambda a, b: W[a, b] >= 0.5),
            "Higher seed (crowd breaks ties)": forward(lambda a, b: (seeds[order[a]], -pct[6][order[a]])
                                                       < (seeds[order[b]], -pct[6][order[b]])),
            "ESPN crowd's bracket": consensus(order, pct),
        }
        pub = simulate_public(order, pct, actual)
        for name, pk in brackets.items():
            pts, hits = score(pk, actual)
            rows.append({"year": y, "bracket": name, "points": pts, "percentile": pctile(pts, pub),
                         "r64": hits[0], "r32": hits[1], "s16": hits[2], "e8": hits[3], "f4": hits[4],
                         "champ": names[order[pk[5][0]]], "champ_hit": bool(hits[5]),
                         "f4_teams": ", ".join(names[order[i]] for i in pk[3])})
        top = sorted(range(64), key=lambda i: -R[5, i])[:5]
        detail.append({"year": y, "champion": names[champ_tid], "champ_seed": seeds[champ_tid],
                       "model_title_p": R[5, pos[champ_tid]], "public_title_p": pct[6][champ_tid],
                       "model_top5": ", ".join(f"{names[order[i]]} {R[5, i]:.0%}" for i in top),
                       "public_med": float(np.median(pub)), "public_p90": float(np.percentile(pub, 90)),
                       "public_p99": float(np.percentile(pub, 99)), "n_entries": n_entries,
                       "r64_acc_model": None})
        gm = pd.read_parquet(ROOT / "data" / "ncaab" / "games_model.parquet", columns=["game_id", "ml_home", "ml_away"])
        tt = t.assign(game_id=t.game_id.astype(str)).merge(gm.assign(game_id=gm.game_id.astype(str)), on="game_id", how="left")
        for gmr in tt.itertuples():
            a, b = pos[gmr.home_id], pos[gmr.away_id]
            pm = W[a, b]
            dec = lambda ml: 1 + (ml / 100 if ml > 0 else 100 / -ml)
            ok = all(pd.notna(v) and abs(v) >= 100 for v in (gmr.ml_home, gmr.ml_away))   # junk medians (-1, -2)
            if ok:
                ih, ia = 1 / dec(gmr.ml_home), 1 / dec(gmr.ml_away); pk = ih / (ih + ia)
            else:
                pk = np.nan
            games.append({"year": y, "rnd": gmr.rnd, "p_model": pm, "p_mkt": pk, "home_won": gmr.winner == gmr.home_id,
                          "dec_h": dec(gmr.ml_home) if ok else np.nan,
                          "dec_a": dec(gmr.ml_away) if ok else np.nan})
        print(y, "done")
    df = pd.DataFrame(rows); dd = pd.DataFrame(detail)
    df.to_csv(ROOT / "reports" / "ncaab_bracket_backtest.csv", index=False)
    write_report(df, dd, sigma, pd.DataFrame(games))


def ml_table(g: pd.DataFrame) -> str:
    g = g.dropna(subset=["p_mkt"]).copy()
    y = g.home_won.astype(float)
    ll = lambda p: -np.mean(y * np.log(p) + (1 - y) * np.log(1 - p))
    out = []
    for name, sub in [("all", g)] + [(str(k), v) for k, v in g.groupby("year")]:
        yy = sub.home_won.astype(float)
        row = {"games": len(sub),
               "model picks right": f"{((sub.p_model > .5) == sub.home_won).mean():.1%}",
               "market fav right": f"{((sub.p_mkt > .5) == sub.home_won).mean():.1%}",
               "model log loss": round(float(-np.mean(yy * np.log(sub.p_model) + (1 - yy) * np.log(1 - sub.p_model))), 3),
               "market log loss": round(float(-np.mean(yy * np.log(sub.p_mkt) + (1 - yy) * np.log(1 - sub.p_mkt))), 3)}
        for thr in (0.03, 0.05):
            eh = sub.p_model - sub.p_mkt
            bh, ba = eh >= thr, -eh >= thr
            ret = np.r_[np.where(sub.home_won[bh], sub.dec_h[bh] - 1, -1), np.where(~sub.home_won[ba], sub.dec_a[ba] - 1, -1)]
            row[f"ML bets edge {int(thr*100)}pp+"] = f"{len(ret)}: {ret.sum():+.1f}u" if len(ret) else "0"
        out.append({"": name, **row})
    return pd.DataFrame(out).to_markdown(index=False)


def write_report(df, dd, sigma, games):
    L = ["# NCAAB model in ESPN Tournament Challenge (backtest, 2026-11-28)\n",
         "Method: see the docstring of `scripts/ncaab_bracket_backtest.py`. Ratings frozen the day before the Round of 64; "
         f"win probability = Phi(ratings margin / {sigma:.2f}). Percentile = vs the public's brackets simulated from ESPN's "
         "Who Picked Whom rates (200,000 per year). 2021 missing (no archived pick table), 2020 no tournament.\n"]
    piv = df.pivot(index="bracket", columns="year", values="percentile").round(1)
    piv["avg"] = piv.mean(axis=1).round(1)
    L += ["## Percentile by year\n", piv.to_markdown(), ""]
    pts = df.pivot(index="bracket", columns="year", values="points"); pts["avg"] = pts.mean(axis=1).round(0)
    L += ["## Points (ESPN 10-20-40-80-160-320, max 1920)\n", pts.to_markdown(), ""]
    L += ["## Model bracket detail\n",
          df[df.bracket == "Model (max expected points)"][["year", "points", "percentile", "r64", "r32", "s16", "e8", "f4",
                                                         "champ", "champ_hit", "f4_teams"]].round(1).to_markdown(index=False), ""]
    L += ["## Moneylines on the real tournament games (model vs closing no-vig market, ESPN DraftKings line)\n",
          ml_table(games), ""]
    L += ["## Each tournament\n", dd.drop(columns=["r64_acc_model"]).round(3).to_markdown(index=False), ""]
    (ROOT / "reports" / "ncaab_bracket_backtest.md").write_text("\n".join(L), encoding="utf-8")
    print("\n".join(L))


if __name__ == "__main__":
    main()
