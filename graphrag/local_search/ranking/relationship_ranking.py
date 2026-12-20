"""RelationshipRanker: rangira relacije koje je našao traversal.

Ocena je zbir tri dela (zbir težina mora biti 1):
  semantic   sličnost pitanja i teksta relacije (oznake čvorova, naziv
             veze i najviše dva dokazna isečka)
  proximity  1 / dubina od seeda; bliže veze su važnije
  evidence   koliko je tvrdnji iza relacije i da li imaju dokazni tekst

Embeder je isti tip kao u indeksu (`Embedder`), pa se pitanje i tekstovi
relacija embeduju sa ispravnim prefiksima (e5: "query: " / "passage: ").
Najjednostavnije je proslediti `EntitySearch.embedder`: tada se u memoriji
drži jedan model, a ne dva.
"""
from __future__ import annotations

import re
from urllib.parse import unquote

import numpy as np
from rdflib import URIRef

from graphrag.graph import PREFIXES, GraphSource

from graphrag.local_search.embeddings.embedders import Embedder
from graphrag.local_search.models import RankedRelationship, TraversalResult, TraversedRelationship
from graphrag.local_search.predicates import predicate_text

# Prioritet oznake čvora: rdfs:label, skos:prefLabel, skosxl:literalForm, dcterms:title, foaf:name.
LABEL_QUERY = """SELECT ?n ?l ?pr WHERE {{
  VALUES ?n {{ {values} }}
  {{ ?n rdfs:label ?l BIND(0 AS ?pr) }} UNION {{ ?n skos:prefLabel ?l BIND(1 AS ?pr) }} UNION
  {{ ?n skosxl:literalForm ?l BIND(2 AS ?pr) }} UNION {{ ?n dcterms:title ?l BIND(3 AS ?pr) }} UNION
  {{ ?n foaf:name ?l BIND(4 AS ?pr) }}
}}"""
_LABEL_BATCH = 100
VERIFICATION_ORDER = {"exact": 0, "normalized": 1, "url": 2}

MAX_EVIDENCE_TEXTS = 1
MAX_EVIDENCE_CHARS = 200

CANDIDATE_LIMIT = 80

class RelationshipRanker:
    def __init__(
        self,
        source: GraphSource,
        embedder: Embedder,
        semantic_weight: float = 0.70,
        proximity_weight: float = 0.15,
        evidence_weight: float = 0.15,
        batch_size: int = 32,
        evidence_texts: int = MAX_EVIDENCE_TEXTS,
        evidence_chars: int = MAX_EVIDENCE_CHARS,
        candidate_limit: int = CANDIDATE_LIMIT,
    ):
        self.evidence_texts = evidence_texts
        self.evidence_chars = evidence_chars
        self.candidate_limit = candidate_limit
        self._vectors: dict[str, np.ndarray] = {}
        self.source = source
        self.embedder = embedder
        self.batch_size = batch_size
        self.weights = {
            "semantic": semantic_weight,
            "proximity": proximity_weight,
            "evidence": evidence_weight,
        }
        if any(w < 0 for w in self.weights.values()):
            raise ValueError("Težine ne mogu biti negativne.")
        if not np.isclose(sum(self.weights.values()), 1.0):
            raise ValueError("Zbir težina mora biti jednak 1.0.")
        # Isti čvorovi se ponavljaju u mnogo relacija; oznaka se traži jednom.
        self._labels: dict[str, str] = {}

    # -- tekst relacije ----------------------------------------------
    def _load_labels(self, nodes) -> None:
        """Jedan upit za sve čvorove kojih još nema u kešu. Prvo svojstvo po
        prioritetu; među više vrednosti istog svojstva abecedno prva, da
        rezultat ne zavisi od redosleda u grafu."""
        missing = sorted({str(n) for n in nodes} - self._labels.keys())
        best: dict[str, tuple[int, str]] = {}
        for i in range(0, len(missing), _LABEL_BATCH):
            chunk = [n for n in missing[i : i + _LABEL_BATCH] if not re.search(r'[<>"{}|\\^`\s]', n)]
            if not chunk:
                continue
            values = " ".join(f"<{n}>" for n in chunk)
            for r in self.source.select(PREFIXES + LABEL_QUERY.format(values=values)):
                cand = (int(float(r["pr"])), r["l"])
                if r["n"] not in best or cand < best[r["n"]]:
                    best[r["n"]] = cand
        for n in missing:
            self._labels[n] = best[n][1] if n in best else self._iri_tail(n)

    @staticmethod
    def _iri_tail(iri: str) -> str:
        return unquote(re.split(r"[/#]", iri.rstrip("/"))[-1]).replace("_", " ")

    def label(self, node) -> str:
        return self._labels.get(str(node)) or self._iri_tail(str(node))

    _label = label

    @staticmethod
    def _predicate_text(predicate: URIRef) -> str:
        return predicate_text(predicate)

    def _evidence_texts(self, relationship: TraversedRelationship) -> list[str]:
        """Najpouzdaniji dokazni isečci (exact pre normalized pre url)."""
        with_text = [a for a in relationship.assertions if a.evidence_text]
        with_text.sort(key=lambda a: (VERIFICATION_ORDER.get(a.verification or "", 3), str(a.assertion_id)))
        return [a.evidence_text[: self.evidence_chars] for a in with_text[: self.evidence_texts]]

    def short_text(self, relationship: TraversedRelationship) -> str:
        return (
            f"{self._label(relationship.subject)} — "
            f"{self._predicate_text(relationship.predicate)} — "
            f"{self._label(relationship.object)}."
        )

    def relationship_text(self, relationship: TraversedRelationship) -> str:
        return " ".join([self.short_text(relationship), *self._evidence_texts(relationship)])

    # -- delovi ocene ------------------------------------------------
    def _semantic_scores(self, query: str, texts: list[str]) -> np.ndarray:
        q = self.embedder.embed_query(query)
        new = sorted({t for t in texts if t not in self._vectors})
        if new:
            vectors = self.embedder.embed_documents(new, batch_size=self.batch_size)
            self._vectors.update(zip(new, vectors))
        docs = np.stack([self._vectors[t] for t in texts])
        return np.clip(docs @ q, 0.0, 1.0)

    @staticmethod
    def _proximity_score(depth: int) -> float:
        return 1.0 if depth < 1 else 1.0 / depth

    @staticmethod
    def _evidence_score(relationship: TraversedRelationship) -> float:
        assertions = relationship.assertions
        if not assertions:
            return 0.0
        count_score = min(len(assertions) / 3.0, 1.0)
        text_score = sum(bool(a.evidence_text) for a in assertions) / len(assertions)
        return 0.60 * count_score + 0.40 * text_score

    # -- rangiranje --------------------------------------------------
    def _total(self, sem: float, relationship: TraversedRelationship) -> float:
        return (
            self.weights["semantic"] * float(sem)
            + self.weights["proximity"] * self._proximity_score(relationship.depth)
            + self.weights["evidence"] * self._evidence_score(relationship)
        )

    def _prefilter(self, query: str, relationships: list, keep: int) -> list:
        """Prvi krug: ocena po kratkom tekstu (jeftino), zadržava se najboljih N."""
        if len(relationships) <= keep:
            return relationships
        sem = self._semantic_scores(query, [self.short_text(r) for r in relationships])
        order = sorted(
            range(len(relationships)),
            key=lambda i: (-self._total(sem[i], relationships[i]),
                           str(relationships[i].subject), str(relationships[i].predicate), str(relationships[i].object)),
        )
        return [relationships[i] for i in order[:keep]]
    
    def rank(
        self,
        query: str,
        traversal_result: TraversalResult,
        top_k: int = 20,
        min_score: float = 0.0,
    ) -> list[RankedRelationship]:
        if top_k < 1:
            raise ValueError("top_k mora biti >= 1.")
        if not 0.0 <= min_score <= 1.0:
            raise ValueError("min_score mora biti između 0 i 1.")
        relationships = list(traversal_result.relationships)
        if not query or not query.strip() or not relationships:
            return []

        self._load_labels(n for r in relationships for n in (r.subject, r.object))
        relationships = self._prefilter(query, relationships, max(self.candidate_limit, top_k))
        semantic = self._semantic_scores(query, [self.relationship_text(r) for r in relationships])

        ranked = []
        for rel, sem in zip(relationships, semantic):
            prox = self._proximity_score(rel.depth)
            evid = self._evidence_score(rel)
            total = (
                self.weights["semantic"] * float(sem)
                + self.weights["proximity"] * prox
                + self.weights["evidence"] * evid
            )
            if total >= min_score:
                ranked.append(RankedRelationship(rel, total, float(sem), prox, evid))

        ranked.sort(key=lambda r: (-r.total_score, str(r.relationship.subject),
                                   str(r.relationship.predicate), str(r.relationship.object)))
        return ranked[:top_k]