from core import *
P, D, G, L = load()
print(D.recal.value_counts().head(12))
O = offers(P, L)
O = O.merge(P[["game_id","player_key","run_id","src","p_play","confidence","game_date"]], on=["game_id","player_key"])
O = sim_probs(O, D)
A = G[["game_id","player_key",*MK]].melt(["game_id","player_key"], var_name="market", value_name="act")
O = O.merge(A, on=["game_id","player_key","market"])
O = O[O.sim_o.notna() & (O.act != O.line)]
O["over"] = (O.act > O.line).astype(float)
O["simp"] = O.sim_o / (1 - O.push)
O.to_parquet(HERE/"offers_graded.parquet")
sb = O[~O.book.isin(DFS)]
print("\nAverage P(over), sportsbook offers (pushes out)")
print(sb.groupby("src").agg(n=("over","size"), actual=("over","mean"), market=("nv_o","mean"), sim=("simp","mean")).round(4))
print(sb.groupby("market").agg(n=("over","size"), actual=("over","mean"), market=("nv_o","mean"), sim=("simp","mean")).round(4))
sb["lb"] = pd.cut(sb.line, [0,2,5,10,15,20,30,60])
print(sb.groupby("lb", observed=True).agg(n=("over","size"), actual=("over","mean"), market=("nv_o","mean"), sim=("simp","mean")).round(4))
