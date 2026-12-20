"""LocalSearchPipeline: pitanje -> pojmovi -> graf -> rangiranje -> dokazi -> kontekst.

Sve komponente se prosleđuju spolja (nema skrivenog učitavanja), pa se
lako zamenjuju u testovima. Za pravi rad koristi `build_pipeline`.

Linker je bilo koji objekat sa `link(pitanje, limit) -> [ConceptHit]`:
leksički (graph.ConceptLinker), semantički ili hibridni (concept_linking).
"""
from __future__ import annotations

import logging
import time
from dataclasses import replace

from graphrag.local_search.models import LocalSearchResult

from graphrag.graph import open_source
from graphrag.local_search.embeddings.embedders import embedder_from_spec
from graphrag.local_search.provenance.provenance_retrieval import ProvenanceRetriever
from graphrag.local_search.ranking.relationship_ranking import RelationshipRanker
from graphrag.local_search.retrieval.concept_linking import build_linker
from graphrag.local_search.retrieval.local_search import LocalSearch
from graphrag.local_search.storage.vector_store import EntityStore
from graphrag.local_search.traversal.graph_traversal import GraphTraversal

log = logging.getLogger(__name__)

class LocalSearchPipeline:
    def __init__(
        self,
        linker,
        traversal,
        ranker,
        provenance,
        local_search,
        max_depth: int = 2,
        max_nodes: int = 100,
        max_relationships: int = 200,
        max_degree: int = 25,
        top_k: int = 60,
        min_score: float = 0.0,
        store: EntityStore | None = None,
    ):
        self.linker = linker
        self.traversal = traversal
        self.ranker = ranker
        self.provenance = provenance
        self.local_search = local_search
        self.traverse_args = dict(
            max_depth=max_depth, max_nodes=max_nodes,
            max_relationships=max_relationships, max_degree=max_degree,
        )
        self.top_k = top_k
        self.min_score = min_score
        self.store = store

    def search(self, question: str) -> LocalSearchResult:
        t = {}
        t0 = time.perf_counter()

        def lap(name):
            nonlocal t0
            now = time.perf_counter()
            t[name] = now - t0
            t0 = now

        hits = self.linker.link(question)
        lap("linker")
        
        if not hits:
            log.info("nijedan pojam nije povezan sa pitanjem")
            self.last_timings = t
            return LocalSearchResult(context="", relationships=(), sources=(), truncated=False)

        traversal = self.traversal.traverse(hits, **self.traverse_args)
        lap("obilazak")

        ranked = self.ranker.rank(question, traversal, top_k=self.top_k, min_score=self.min_score)
        lap("rangiranje")
        
        evidence = self.provenance.retrieve(ranked)
        lap("dokazi")
        
        result = self.local_search.build(evidence, self.ranker.label)
        lap("kontekst")
        
        self.last_timings = t
        
        return replace(result, truncated=result.truncated or traversal.truncated)

    def close(self) -> None:
        """Zatvara Qdrant bazu (lokalni režim je drži zaključanom)."""
        if self.store is not None:
            self.store.close()
            self.store = None

    def __enter__(self):
        return self

    def __exit__(self, *exc):
        self.close()

def _open_oxigraph():
    """Ako je baza napravljena (load_oxigraph.py), koristi nju: sadrži i graf
    porekla, pa `load_prov` nije potreban. Inače vraća None."""
    from graphrag import config

    path = getattr(config, "OXIGRAPH_PATH", None)
    if not path or not (path / "CURRENT").exists():
        return None
    from graphrag.local_search.storage.oxigraph_source import OxigraphSource

    return OxigraphSource(path)

def build_pipeline(linker_kind: str = "hybrid", load_prov: bool = True, **limits) -> LocalSearchPipeline:
    source = _open_oxigraph() or open_source(load_prov=load_prov)
    store = EntityStore.connect()
    embedder = embedder_from_spec(store.require_manifest()["embedder"])
    embedder.embed_query("zagrevanje modela")
    return LocalSearchPipeline(
        linker=build_linker(linker_kind, source, store),
        traversal=GraphTraversal(source),
        ranker=RelationshipRanker(source, embedder),
        provenance=ProvenanceRetriever(source),
        local_search=LocalSearch(**limits),
        store=store,
    )