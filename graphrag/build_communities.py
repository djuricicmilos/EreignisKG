import igraph as ig
import leidenalg as la
import json

PKL = r"C:\Users\Marija\OneDrive - Republički zavod za statistiku\Desktop\Master\Semantički veb\Projekat 2\EreignisKG_outputs\outputs\projection.pkl"
OUT = r"C:\Users\Marija\OneDrive - Republički zavod za statistiku\Desktop\Master\Semantički veb\Projekat 2\EreignisKG_outputs\outputs\communities.json"

G = ig.Graph.Read_Pickle(PKL)
G = G.connected_components().giant()

LEVELS = {"coarse": 1.0, "fine": 5.0}
result = {}
for name, res in LEVELS.items():
    part = la.find_partition(G, la.RBConfigurationVertexPartition,
                             weights="weight", resolution_parameter=res, seed=42)
    comms = {}
    for cid, members in enumerate(part):
        if len(members) < 10:
            continue
        concepts = [G.vs[i]["label"] or G.vs[i]["iri"] for i in members if G.vs[i]["type"] == "concept"]
        comms[str(cid)] = {"size": len(members), "n_concepts": len(concepts), "concepts": concepts}
    result[name] = comms
    print(f"{name} (res={res}): {len(comms)} zajednica >=10")

with open(OUT, "w", encoding="utf-8") as f:
    json.dump(result, f, ensure_ascii=False, indent=2)
print("Snimljeno:", OUT)

# pogledaj 6 najvećih FINE zajednica — prvih 20 pojmova svake
fine = result["fine"]
for cid in sorted(fine, key=lambda c: -fine[c]["size"])[:6]:
    c = fine[cid]
    print(f"\n--- fine {cid} | {c['size']} čvorova, {c['n_concepts']} pojmova ---")
    print(", ".join(c["concepts"][:20]))