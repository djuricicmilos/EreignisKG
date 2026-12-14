import igraph as ig
import leidenalg as la

PKL = r"C:\Users\Marija\OneDrive - Republički zavod za statistiku\Desktop\Master\Semantički veb\Projekat 2\EreignisKG_outputs\outputs\projection.pkl"

G = ig.Graph.Read_Pickle(PKL)
G = G.connected_components().giant()        # radimo nad najvećom komponentom
print(f"LCC: {G.vcount():,} čvorova | {G.ecount():,} ivica | pojmova: {G.vs['type'].count('concept'):,}")

print("\n res | #zajednica | >=5 čl. | >=10 čl. | najvećih 5")
for res in [0.2, 0.5, 1.0, 2.0, 5.0]:
    part = la.find_partition(G, la.RBConfigurationVertexPartition,
                             weights="weight", resolution_parameter=res, seed=42)
    sizes = sorted(part.sizes(), reverse=True)
    n5  = sum(1 for s in sizes if s >= 5)
    n10 = sum(1 for s in sizes if s >= 10)
    print(f"{res:>4} | {len(part):>10,} | {n5:>6} | {n10:>7} | {sizes[:5]}")