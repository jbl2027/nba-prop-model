"""Master offer table: every morning offer (sportsbooks + PrizePicks) with consensus fair P at the offer's line (morning and
closing), shifted between lines with the simulated distribution shape (V1, no recal), and the result."""
import pickle
from core import *
import simrun as S
P, D, G, L = load()
F = pickle.load(open(HERE / "F01.pkl", "rb")); F1, x = F["F1"], F["x"]
O = offers(P, L).merge(P[["game_id", "player_key", "run_id", "src", "p_play", "confidence", "game_date", "player_name", "team", "opp"]], on=["game_id", "player_key"])
C = offers(P, L, at="close")
A = G[["game_id", "player_key", *MK]].melt(["game_id", "player_key"], var_name="market", value_name="act")
O = O.merge(A, on=["game_id", "player_key", "market"])
key = ["game_id", "player_key", "market"]

def simp(df, line_col):
    po, pp = S.p_over(F1, x, df.rename(columns={line_col: "line"})[["game_id", "player_key", "market", "line"]])
    return po / np.where(pp < 1, 1 - pp, 1)

def fair_at(target, books, tag):
    """target: rows with key + 'tline'; books: rows with key + line + nv_o (sportsbooks). mean over books of nv + shape shift."""
    b = books[~books.book.isin(DFS)][key + ["book", "line", "nv_o"]].rename(columns={"line": "bline", "nv_o": "bnv"})
    t = target[key + ["tline"]].drop_duplicates()
    m = t.merge(b, on=key)
    m["s_t"] = simp(m, "tline"); m["s_b"] = simp(m, "bline")
    m["f"] = np.clip(m.bnv + (m.s_t - m.s_b), 0.02, 0.98)
    m["same"] = m.tline == m.bline
    agg = m.groupby(key + ["tline"]).agg(**{f"fair_{tag}": ("f", "mean"), f"nb_{tag}": ("book", "nunique"), f"nsame_{tag}": ("same", "sum")}).reset_index()
    pin = m[m.book == "pinnacle"].groupby(key + ["tline"]).f.mean().rename(f"pin_{tag}").reset_index()
    return agg.merge(pin, on=key + ["tline"], how="left")

O["tline"] = O.line
O = O.merge(fair_at(O, O, "am"), on=key + ["tline"], how="left").merge(fair_at(O, C, "close"), on=key + ["tline"], how="left")
# same-book closing
cb = C[key + ["book", "line", "nv_o", "over_price", "under_price"]].rename(columns={"line": "c_line", "nv_o": "c_nv", "over_price": "c_op", "under_price": "c_up"})
O = O.merge(cb, on=key + ["book"], how="left")
O["sim1"] = simp(O, "line")
po, pp = S.p_over(F1, x, O[["game_id", "player_key", "market", "line"]]); O["push1"] = pp
F0 = F["F0"]; po0, pp0 = S.p_over(F0, x, O[["game_id", "player_key", "market", "line"]]); O["sim0"] = po0 / np.where(pp0 < 1, 1 - pp0, 1); O["push0"] = pp0
O["result"] = np.where(O.act > O.line, "over", np.where(O.act < O.line, "under", "push"))
O = O.drop(columns=["tline"])
O.to_parquet(HERE / "master.parquet")
print(len(O), O.src.value_counts().to_dict(), "fair_close coverage", O.fair_close.notna().mean().round(3), "pin", O.pin_am.notna().mean().round(3))
print(O[["nv_o", "fair_am", "fair_close", "sim0", "sim1"]].describe().round(3))
