import igraph as ig
import leidenalg as la
from pydantic import BaseModel
from typing import List
import anthropic

PKL = r"C:\Users\Marija\OneDrive - Republički zavod za statistiku\Desktop\Master\Semantički veb\Projekat 2\EreignisKG_outputs\outputs\projection.pkl"

RES        = 5.0               # fine nivo (182 zajednice)
MIN_SIZE   = 10
MAX_LABELS = 60
N_DRYRUN   = 3
MODEL      = "claude-sonnet-5-5"

G = ig.Graph.Read_Pickle(PKL).connected_components().giant()
part = la.find_partition(
    G, la.RBConfigurationVertexPartition,
    weights="weight", resolution_parameter=RES, seed=42,
)
comms = [list(c) for c in part if len(c) >= MIN_SIZE]
print(f"{len(comms)} zajednica >= {MIN_SIZE} članova\n")

def top_concepts(members):
    c = [i for i in members if G.vs[i]["type"] == "concept"]
    c.sort(key=lambda i: G.degree(i), reverse=True)
    return [G.vs[i]["label"] for i in c[:MAX_LABELS]], len(c)

class Finding(BaseModel):
    summary: str
    explanation: str

class CommunityReport(BaseModel):
    title: str
    summary: str
    rating: float
    rating_explanation: str
    findings: List[Finding]

SYSTEM = """You are a scholar of Heidegger and ancient Greek philosophy analyzing a \
knowledge graph built from Heidegger's collected works and his readings of the Greeks. \
You are given ONE community: a cluster of concepts that co-occur and are discussed together \
across the corpus. Concept labels are in their source languages (German, Ancient Greek, Latin).

Write a COMMUNITY REPORT naming this cluster as a coherent philosophical theme. Stay grounded \
in the concepts actually listed — never invent concepts that are not present. If the cluster \
spans more than one theme, say so explicitly.

- title: short scholarly name for the theme (English; keep key German/Greek terms).
- summary: 3-5 sentences on what unifies these concepts.
- rating: 0-10, how significant and internally coherent this community is as a theme.
- rating_explanation: one sentence.
- findings: 3-5 points, each a short `summary` and a fuller `explanation` that cites \
specific concepts from the list."""

client = anthropic.Anthropic()

for cid, members in enumerate(comms[:N_DRYRUN]):
    labels, n_con = top_concepts(members)
    user = (
        f"Community size: {len(members)} nodes, {n_con} concepts.\n"
        f"Central concepts (most connected first):\n- " + "\n- ".join(labels)
    )
    resp = client.messages.parse(
        model=MODEL, max_tokens=4000,
        system=SYSTEM,
        messages=[{"role": "user", "content": user}],
        output_format=CommunityReport,
    )
    r = resp.parsed_output
    print("=" * 72)
    print(f"ZAJEDNICA {cid}   (size {len(members)}, concepts {n_con})")
    print(f"TITLE : {r.title}")
    print(f"RATING: {r.rating}  — {r.rating_explanation}")
    print(f"SUMMARY:\n{r.summary}\n")
    for f in r.findings:
        print(f"  • {f.summary}\n    {f.explanation}")
    u = resp.usage
    print(f"\n[tokens] in={u.input_tokens}  out={u.output_tokens}\n")