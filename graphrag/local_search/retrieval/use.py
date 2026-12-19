
from time import perf_counter

from knowledge_graph.ekg import config
from rdflib import Graph

from graphrag.local_search.retrieval.entity_resolution import EntityResolver
from graphrag.local_search.retrieval.graph_traversal import GraphTraversal
from graphrag.local_search.retrieval.relationship_ranking import RelationshipRanker
from graphrag.local_search.retrieval.provenance_retrieval import ProvenanceRetriever
from graphrag.local_search.retrieval.local_search import LocalSearch


def log(message):
    print(f"[{perf_counter() - start:.2f}s] {message}", flush=True)


start = perf_counter()

# 1. Entity resolution.
log("Ucitavanje EntityResolver-a...")

resolver = EntityResolver.from_json(
    config.KG_DIR / "entities.json"
)

log(f"EntityResolver ucitan: {len(resolver.entities)} entiteta.")

# 2. Ucitavanje RDF grafova.
log("Ucitavanje glavnog RDF grafa...")

kg_graph = Graph()
kg_graph.parse(
    config.OUT_DIR / "rdf" / "ereignis_kg.ttl",
    format="turtle"
)

log(f"Glavni RDF graf ucitan: {len(kg_graph):,} triples.")

log("Ucitavanje provenance RDF grafa...")

provenance_graph = Graph()
provenance_graph.parse(
    config.OUT_DIR / "rdf" / "ereignis_provenance.ttl",
    format="turtle"
)

log(f"Provenance RDF graf ucitan: {len(provenance_graph):,} triples.")

# 3. Graph traversal.
log("Inicijalizacija GraphTraversal-a...")

traversal = GraphTraversal(
    kg_graph=kg_graph,
    provenance_graph=provenance_graph,
    entities=resolver.entities,
    resource_namespace=config.EK_RES,
    ek_namespace=config.EK_NS,
)

log("GraphTraversal inicijalizovan.")

# 4. Relationship ranking.
log("Inicijalizacija RelationshipRanker-a...")

ranker = RelationshipRanker(
    graph=kg_graph,
    entities=resolver.entities,
    uri_entity_map=traversal.uri_entity_map,
)

log("RelationshipRanker inicijalizovan.")

# 5. Provenance retrieval.
log("Inicijalizacija ProvenanceRetriever-a...")

provenance_retriever = ProvenanceRetriever(
    provenance_graph=provenance_graph,
    ek_namespace=config.EK_NS,
)

log("ProvenanceRetriever inicijalizovan.")

# 6. Local search.
local_search = LocalSearch()

log("LocalSearch inicijalizovan.")

########################################################################
# POSTUPAK IZVRSAVANJA
########################################################################

query = "How does Ereignis relate to Being?"

# 1. Entity resolution.
log(f"Pokretanje Entity Resolution-a: {query}")

resolved_entities = resolver.resolve_query(
    query,
    limit_per_mention=10,
)

log(f"Pronadjeno kandidata: {len(resolved_entities)}")

for match in resolved_entities:
    print(f"  {match}", flush=True)

# 2. Graph traversal.
log("Pokretanje Graph Traversal-a...")

traversal_result = traversal.traverse(
    entity_matches=resolved_entities,
    max_depth=2,
    max_nodes=100,
    max_relationships=200,
)

log(
    f"Traversal zavrsen: "
    f"{len(traversal_result.relationships)} relacija, "
    f"{traversal_result.visited_nodes} posecenih cvorova, "
    f"truncated={traversal_result.truncated}"
)

# 3. Relationship ranking.
log("Pokretanje Relationship Ranking-a...")

ranked_relationships = ranker.rank(
    query=query,
    traversal_result=traversal_result,
    top_k=50,
    min_score=0.30,
)

log(f"Rangiranje zavrseno: {len(ranked_relationships)} relacija.")

for item in ranked_relationships[:5]:
    print(
        f"  score={item.total_score:.4f} | "
        f"semantic={item.semantic_score:.4f} | "
        f"depth={item.relationship.depth}",
        flush=True
    )

# 4. Provenance retrieval.
log("Pokretanje Provenance Retrieval-a...")

provenance_results = provenance_retriever.retrieve(
    ranked_relationships
)

log(f"Pronadjeno provenance zapisa: {len(provenance_results)}")

# 5. Local search.
log("Formiranje Local Search konteksta...")

result = local_search.search(
    ranked_relationships,
    provenance_results,
)

log(f"Local Search zavrsen. Truncated={result.truncated}")

print("\n" + "=" * 70)
print("GENERISANI KONTEKST")
print("=" * 70)

print(repr(result.context))

log("Izvrsavanje zavrseno.")
