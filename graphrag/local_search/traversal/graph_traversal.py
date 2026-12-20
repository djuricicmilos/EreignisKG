"""GraphTraversal: od početnih čvorova (seedova) širi pretragu kroz graf.

Radi preko `GraphSource.select`, kao ostatak GraphRAG sloja, pa isti kod
radi nad Fuseki-jem i nad lokalnim rdflib grafom. Graf porekla (5,18M
trojki) se ne učitava i ne indeksira unapred: dokazi se traže grupnim
upitom, samo za relacije koje je traversal zaista našao.

Seedovi su IRI-ji pojmova koje je našao linker.

Veze koje se ne prate (`skip_predicates`): rdf:type i sve veze koje
vode ka veb stranicama. Stranica nije susedni pojam nego izvor; do nje
se stiže preko dokaza (prov:wasDerivedFrom), a pojam ima hiljade stranica
koje bi popunile ceo limit relacija. Ontologija se ne učitava u graf, pa
podsvojstva (ek:citesPage, ek:nextPage...) treba navesti jedno po jedno.

Dodatna zaštita: `max_degree` ograničava broj veza po čvoru, smeru i
predikatu. Veze se uzimaju sortirano, pa su rezultati ponovljivi.
"""
from __future__ import annotations

import re
from collections import defaultdict, deque
from typing import Iterable

from rdflib import URIRef
from rdflib.namespace import RDF

from graphrag.graph import PREFIXES, GraphSource
from graphrag.local_search.models import (
    AssertionEvidence,
    TraversalResult,
    TraversedRelationship,
)

EK = "https://beyng.com/kg/ontology#"

PAGE_PREDICATES = tuple(
    EK + name
    for name in (
        "discussesConcept", "mentionsTerm", "linksTo", "citesPage", "nextPage",
        "previousPage", "correspondsTo", "pageOf", "presentsText", "cites",
        "fromPage", "toPublication", "expresses",
    )
)
TECHNICAL_PREDICATES = (
    "http://www.w3.org/2004/02/skos/core#inScheme",
    EK + "sourceTerm",
    EK + "targetTerm",
)
DEFAULT_SKIP = (str(RDF.type),) + PAGE_PREDICATES + TECHNICAL_PREDICATES

_UNSAFE = re.compile(r'[<>"{}|\\^`\s]')
_BATCH = 50


def _safe(iri: str) -> bool:
    return bool(iri) and not _UNSAFE.search(iri)


class GraphTraversal:
    def __init__(
        self,
        source: GraphSource,
        skip_predicates: Iterable[str] = DEFAULT_SKIP,
        ek_namespace: str = EK,
    ):
        self.source = source
        self.EK = ek_namespace
        self.skip_predicates = tuple(dict.fromkeys(str(p) for p in skip_predicates))
        self._filter = (
            "FILTER(?p NOT IN (" + ", ".join(f"<{p}>" for p in self.skip_predicates if _safe(p)) + "))"
            if self.skip_predicates else ""
        )
        self._cache: dict[tuple[str, str], list[tuple[str, str]]] = {}

    # -- susedi ------------------------------------------------------
    def _edges(self, node: str, direction: str) -> list[tuple[str, str]]:
        """[(predikat, drugi_kraj)] sortirano; samo IRI čvorovi."""
        key = (node, direction)
        if key not in self._cache:
            if direction == "outgoing":
                body = f"<{node}> ?p ?x . FILTER(isIRI(?x))"
            else:
                body = f"?x ?p <{node}> . FILTER(isIRI(?x))"
            rows = self.source.select(PREFIXES + f"SELECT ?p ?x WHERE {{ {body} {self._filter} }}")
            self._cache[key] = sorted({(r["p"], r["x"]) for r in rows})
        return self._cache[key]

    def _neighbors(self, node: str, directions: tuple[str, ...], max_degree: int):
        """(s, p, o, sused, smer); ograničenje važi po predikatu i smeru."""
        for direction in ("outgoing", "incoming"):
            if direction not in directions:
                continue
            taken: dict[str, int] = defaultdict(int)
            for p, other in self._edges(node, direction):
                if taken[p] >= max_degree or not _safe(other):
                    continue
                taken[p] += 1
                if direction == "outgoing":
                    yield node, p, other, other, direction
                else:
                    yield other, p, node, other, direction

    def _exists(self, node: str) -> bool:
        if not _safe(node):
            return False
        rows = self.source.select(
            PREFIXES + f"SELECT ?p WHERE {{ {{ <{node}> ?p ?o }} UNION {{ ?s ?p <{node}> }} }} LIMIT 1"
        )
        return bool(rows)

    # -- dokazi ------------------------------------------------------
    def _fetch_assertions(self, triples: list[tuple[str, str, str]]) -> dict[tuple, tuple[AssertionEvidence, ...]]:
        """Grupno: {(s, p, o): (AssertionEvidence, ...)} za zadate trojke."""
        found: dict[tuple, dict[str, dict]] = defaultdict(dict)
        for i in range(0, len(triples), _BATCH):
            chunk = [t for t in triples[i : i + _BATCH] if all(_safe(x) for x in t)]
            if not chunk:
                continue
            values = " ".join(f"(<{s}> <{p}> <{o}>)" for s, p, o in chunk)
            rows = self.source.select(
                PREFIXES
                + f"""SELECT ?s ?p ?o ?a ?src ?txt ?ver ?meth WHERE {{
                  VALUES (?s ?p ?o) {{ {values} }}
                  ?a rdf:subject ?s ; rdf:predicate ?p ; rdf:object ?o .
                  OPTIONAL {{ ?a prov:wasDerivedFrom ?src }}
                  OPTIONAL {{ ?a ek:evidenceText ?txt }}
                  OPTIONAL {{ ?a ek:verification ?ver }}
                  OPTIONAL {{ ?a ek:extractionMethod ?meth }}
                }}""",
                prov=True,
            )
            for r in sorted(rows, key=lambda r: (r["a"], r.get("src", ""), r.get("txt", ""))):
                found[(r["s"], r["p"], r["o"])].setdefault(r["a"], r)   # jedan red po tvrdnji
        return {
            key: tuple(
                AssertionEvidence(
                    assertion_id=URIRef(a),
                    source_uri=URIRef(r["src"]) if r.get("src") else None,
                    evidence_text=r.get("txt"),
                    verification=r.get("ver"),
                    extraction_method=r.get("meth"),
                )
                for a, r in sorted(by_id.items())
            )
            for key, by_id in found.items()
        }

    @staticmethod
    def _seed_iri(seed) -> str:
        """IRI (str/URIRef) ili objekat sa atributom `iri` (ConceptHit, EntityHit)."""
        return str(getattr(seed, "iri", seed))

    # -- pretraga ----------------------------------------------------
    def traverse(
        self,
        seeds: Iterable,
        max_depth: int = 2,
        max_nodes: int = 100,
        max_relationships: int = 200,
        max_degree: int = 25,
        directions: tuple[str, ...] = ("outgoing", "incoming"),
    ) -> TraversalResult:
        """BFS od svakog seeda, redom kojim su zadati (najbolji prvi), pa pri
        dostizanju `max_relationships` ostaju relacije najboljih seedova."""
        if max_depth < 0 or max_nodes < 1 or max_relationships < 1 or max_degree < 1:
            raise ValueError("max_depth >= 0; max_nodes, max_relationships, max_degree >= 1")
        if not directions or not set(directions) <= {"outgoing", "incoming"}:
            raise ValueError("directions: 'outgoing' i/ili 'incoming'")

        found: list[dict] = []
        seen: set[tuple] = set()
        all_visited: set[str] = set()
        truncated = False
        used_seeds: list[str] = []

        for seed in dict.fromkeys(self._seed_iri(s) for s in seeds):
            if not self._exists(seed):
                continue
            used_seeds.append(seed)
            visited = {seed}
            queue = deque([(seed, 0)])
            while queue:
                node, depth = queue.popleft()
                if depth >= max_depth:
                    continue
                for s, p, o, neighbor, direction in self._neighbors(node, directions, max_degree):
                    if (s, p, o) not in seen:
                        if len(found) >= max_relationships:
                            truncated = True
                            break
                        seen.add((s, p, o))
                        found.append(dict(seed=seed, s=s, p=p, o=o, frm=node, to=neighbor,
                                          direction=direction, depth=depth + 1))
                    if neighbor not in visited:
                        if len(visited) >= max_nodes:
                            truncated = True
                            continue
                        visited.add(neighbor)
                        queue.append((neighbor, depth + 1))
                if truncated and len(found) >= max_relationships:
                    break
            all_visited |= visited
            if len(found) >= max_relationships:
                break

        evidence = self._fetch_assertions([(f["s"], f["p"], f["o"]) for f in found])
        relationships = [
            TraversedRelationship(
                seed_iri=f["seed"],
                subject=URIRef(f["s"]), predicate=URIRef(f["p"]), object=URIRef(f["o"]),
                from_node=URIRef(f["frm"]), to_node=URIRef(f["to"]),
                direction=f["direction"], depth=f["depth"],
                assertions=evidence.get((f["s"], f["p"], f["o"]), ()),
            )
            for f in found
        ]
        return TraversalResult(
            seed_iris=used_seeds,
            relationships=relationships,
            visited_nodes=len(all_visited),
            truncated=truncated,
        )