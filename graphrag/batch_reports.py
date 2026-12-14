import igraph as ig
import leidenalg as la
import json, time
import anthropic
from anthropic.types.message_create_params import MessageCreateParamsNonStreaming
from anthropic.types.messages.batch_create_params import Request

PKL = r"C:\Users\Marija\OneDrive - Republički zavod za statistiku\Desktop\Master\Semantički veb\Projekat 2\EreignisKG_outputs\outputs\projection.pkl"
OUT = r"C:\Users\Marija\OneDrive - Republički zavod za statistiku\Desktop\Master\Semantički veb\Projekat 2\EreignisKG_outputs\outputs\reports.json"

MODEL      = "claude-sonnet-5-5"
MAX_LABELS = 60
MIN_SIZE   = 10
LEVELS     = {"coarse": 1.0, "fine": 5.0}   # hijerarhija: res=1.0 i res=5.0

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

SCHEMA = {
    "type": "object",
    "properties": {
        "title": {"type": "string"},
        "summary": {"type": "string"},
        "rating": {"type": "number"},
        "rating_explanation": {"type": "string"},
        "findings": {
            "type": "array",
            "items": {
                "type": "object",
                "properties": {
                    "summary": {"type": "string"},
                    "explanation": {"type": "string"},
                },
                "required": ["summary", "explanation"],
                "additionalProperties": False,
            },
        },
    },
    "required": ["title", "summary", "rating", "rating_explanation", "findings"],
    "additionalProperties": False,
}

# --- graf ---
G = ig.Graph.Read_Pickle(PKL).connected_components().giant()

def top_concepts(members):
    c = [i for i in members if G.vs[i]["type"] == "concept"]
    c.sort(key=lambda i: G.degree(i), reverse=True)
    return [G.vs[i]["label"] for i in c[:MAX_LABELS]], len(c)

# --- napravi sve zahteve (oba nivoa) ---
requests, meta = [], {}
for level, res in LEVELS.items():
    part = la.find_partition(
        G, la.RBConfigurationVertexPartition,
        weights="weight", resolution_parameter=res, seed=42,
    )
    comms = [list(c) for c in part if len(c) >= MIN_SIZE]
    print(f"{level}: {len(comms)} zajednica")
    for cid, members in enumerate(comms):
        labels, n_con = top_concepts(members)
        cuid = f"{level}-{cid}"
        user = (
            f"Community size: {len(members)} nodes, {n_con} concepts.\n"
            f"Central concepts (most connected first):\n- " + "\n- ".join(labels)
        )
        requests.append(Request(
            custom_id=cuid,
            params=MessageCreateParamsNonStreaming(
                model=MODEL, max_tokens=4000,
                system=SYSTEM,
                messages=[{"role": "user", "content": user}],
                output_config={"format": {"type": "json_schema", "schema": SCHEMA}},
            ),
        ))
        meta[cuid] = {"level": level, "cid": cid,
                      "size": len(members), "n_concepts": n_con}

print(f"\nUkupno {len(requests)} zahteva. Šaljem batch...")
client = anthropic.Anthropic()
batch = client.messages.batches.create(requests=requests)
print("batch id:", batch.id)

# --- čekaj (batch obično < 1h) ---
while True:
    b = client.messages.batches.retrieve(batch.id)
    if b.processing_status == "ended":
        break
    print("  ...", b.processing_status, b.request_counts)
    time.sleep(60)
print("Gotovo:", b.request_counts)

# --- pokupi rezultate (stižu bilo kojim redom -> ključ po custom_id) ---
reports, fails = {}, []
for res in client.messages.batches.results(batch.id):
    cuid = res.custom_id
    if res.result.type == "succeeded":
        text = next((x.text for x in res.result.message.content if x.type == "text"), "")
        rep = json.loads(text)
        rep.update(meta[cuid])
        reports[cuid] = rep
    else:
        fails.append((cuid, res.result.type))

with open(OUT, "w", encoding="utf-8") as f:
    json.dump(reports, f, ensure_ascii=False, indent=2)
print(f"\nSnimljeno {len(reports)} izveštaja -> {OUT}")
if fails:
    print("NEUSPELI:", fails)