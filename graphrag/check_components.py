import igraph as ig
from collections import Counter

G = ig.Graph.Read_Pickle(r"C:\Users\Marija\OneDrive - Republički zavod za statistiku\Desktop\Master\Semantički veb\Projekat 2\EreignisKG_outputs\outputs\projection.pkl")

comp  = G.connected_components()
sizes = comp.sizes()
giant = sizes.index(max(sizes))                      # id najveće komponente
mem   = comp.membership

concepts_total = G.vs["type"].count("concept")
concepts_giant = sum(1 for i, m in enumerate(mem) if m == giant and G.vs[i]["type"] == "concept")
print(f"Pojmova ukupno: {concepts_total:,} | u najvećoj: {concepts_giant:,} ({concepts_giant/concepts_total:.1%})")

tail_types = Counter(G.vs[i]["type"] for i, m in enumerate(mem) if m != giant)
print("Rep (van najveće) po tipu:", dict(tail_types))