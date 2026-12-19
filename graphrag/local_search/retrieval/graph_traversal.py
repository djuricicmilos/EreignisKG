
from __future__ import annotations

from collections import deque, defaultdict
from pathlib import Path
from urllib.parse import quote

from rdflib import Graph, Literal, Namespace, URIRef
from rdflib.namespace import PROV, RDF

from .models import (
    AssertionEvidence,
    TraversedRelationship,
    TraversalResult,
)


class GraphTraversal:

    SAFE = set("-_./~:")

    def __init__(
        self,
        kg_graph: Graph,
        provenance_graph: Graph,
        entities: dict[str, dict],
        resource_namespace: str,
        ek_namespace: str,
    ):
        """
        Args:
            kg_graph:
                Glavni RDF knowledge graph.

            provenance_graph:
                RDF graf sa Assertion čvorovima.

            entities:
                Rečnik entiteta iz entities.json,
                indeksiran prema entity ID-ju.

            resource_namespace:
                Vrednost config.EK_RES.

            ek_namespace:
                Vrednost config.EK_NS.
        """

        self.kg = kg_graph
        self.provenance = provenance_graph
        self.entities = entities

        self.RES = Namespace(resource_namespace)
        self.EK = Namespace(ek_namespace)

        # Mapiranje entity ID -> RDF URI.
        self.entity_uri_map = self._build_entity_uri_map()

        # Mapiranje RDF URI -> entity ID.
        self.uri_entity_map = {
            uri: entity_id
            for entity_id, uri in self.entity_uri_map.items()
        }

        # Indeks dokaza: RDF trojka -> Assertion čvorovi.
        self.assertion_index = self._build_assertion_index()

        # RDF tip čvora ne tretiramo kao semantičku relaciju
        # za potrebe lokalnog proširivanja.
        self.excluded_predicates = {
            RDF.type
        }

    # --------------------------------------------------
    # URI MAPIRANJE
    # --------------------------------------------------

    @classmethod
    def _iri_part(cls, local: str) -> str:
        """
        Ista logika kodiranja kao u rdf_build.py.
        """

        result = []

        for char in local:

            if char.isalnum() or char in cls.SAFE:
                result.append(char)

            else:
                result.extend(
                    f"%{byte:02X}"
                    for byte in char.encode("utf-8")
                )

        return "".join(result)

    @staticmethod
    def _page_uri(url: str) -> URIRef:
        """
        Ista URL normalizacija kao u rdf_build.py.
        """

        encoded_url = quote(
            url,
            safe=":/?#[]@!$&'()*+,;=%"
        )

        return URIRef(encoded_url)

    def _entity_uri(self, entity_id: str) -> URIRef:
        """
        Pretvara entity ID u RDF URI.
        """

        entity = self.entities[entity_id]

        if (
            entity["type"] == "WebPage"
            and entity.get("sources")
        ):
            return self._page_uri(
                entity["sources"][0]
            )

        return URIRef(
            str(self.RES) + self._iri_part(entity_id)
        )

    def _build_entity_uri_map(self):
        """
        Gradi mapiranje entity ID -> URIRef.
        """

        return {
            entity_id: self._entity_uri(entity_id)
            for entity_id in self.entities
        }

    # --------------------------------------------------
    # PROVENANCE INDEX
    # --------------------------------------------------

    def _build_assertion_index(self):
        """
        Indeksira Assertion čvorove prema RDF trojci.

        Ključ:
            (subject, predicate, object)

        Vrednost:
            Lista Assertion URI-ja.
        """

        index = defaultdict(list)

        for assertion in self.provenance.subjects(
            RDF.type,
            self.EK.Assertion
        ):

            subject = self.provenance.value(
                assertion,
                RDF.subject
            )

            predicate = self.provenance.value(
                assertion,
                RDF.predicate
            )

            obj = self.provenance.value(
                assertion,
                RDF.object
            )

            if None in (subject, predicate, obj):
                continue

            index[
                (subject, predicate, obj)
            ].append(assertion)

        return index

    def _get_assertions(
        self,
        subject: URIRef,
        predicate: URIRef,
        obj: URIRef,
    ) -> tuple[AssertionEvidence, ...]:

        assertion_ids = self.assertion_index.get(
            (subject, predicate, obj),
            []
        )

        evidence = []

        for assertion in assertion_ids:

            evidence.append(
                AssertionEvidence(
                    assertion_id=assertion,
                    source_uri=self.provenance.value(
                        assertion, PROV.wasDerivedFrom
                    ),
                    evidence_text=self._literal_value(
                        self.provenance, assertion, self.EK.evidenceText
                    ),
                    verification=self._literal_value(
                        self.provenance, assertion, self.EK.verification
                    ),
                    extraction_method=self._literal_value(
                        self.provenance, assertion, self.EK.extractionMethod
                    ),
                )
            )

        return tuple(evidence)

    @staticmethod
    def _literal_value(
        graph: Graph,
        subject: URIRef,
        predicate: URIRef,
    ) -> str | None:

        value = graph.value(subject, predicate)

        if isinstance(value, Literal):
            return str(value)

        return None

    # --------------------------------------------------
    # NEIGHBOURS
    # --------------------------------------------------

    def _get_neighbors(
        self,
        node: URIRef,
        directions: tuple[str, ...],
    ):
        """
        Vraća susedne čvorove u traženim smerovima.

        Svaki rezultat sadrži:
            subject, predicate, object,
            neighbor, direction
        """

        if "outgoing" in directions:

            for subject, predicate, obj in self.kg.triples(
                (node, None, None)
            ):

                if predicate in self.excluded_predicates:
                    continue

                if not isinstance(obj, URIRef):
                    continue

                yield (
                    subject,
                    predicate,
                    obj,
                    obj,
                    "outgoing",
                )

        if "incoming" in directions:

            for subject, predicate, obj in self.kg.triples(
                (None, None, node)
            ):

                if predicate in self.excluded_predicates:
                    continue

                if not isinstance(subject, URIRef):
                    continue

                yield (
                    subject,
                    predicate,
                    obj,
                    subject,
                    "incoming",
                )

    # --------------------------------------------------
    # GRAPH TRAVERSAL
    # --------------------------------------------------

    def traverse(
        self,
        entity_matches,
        max_depth: int = 2,
        max_nodes: int = 100,
        max_relationships: int = 200,
        directions: tuple[str, ...] = (
            "outgoing",
            "incoming",
        ),
    ) -> TraversalResult:
        """
        Proširuje početne entitete kroz RDF graf koristeći BFS.

        entity_matches:
            Lista EntityMatch rezultata iz EntityResolver-a.

        max_depth:
            Maksimalna udaljenost od početnog entiteta.

        max_nodes:
            Maksimalan broj posećenih čvorova po početnom entitetu.

        max_relationships:
            Maksimalan broj vraćenih relacija.

        directions:
            outgoing, incoming ili oba.
        """

        if max_depth < 0:
            raise ValueError("max_depth mora biti >= 0.")

        if max_nodes < 1:
            raise ValueError("max_nodes mora biti >= 1.")

        if max_relationships < 1:
            raise ValueError(
                "max_relationships mora biti >= 1."
            )

        if not directions or not set(directions).issubset(
            {"outgoing", "incoming"}
        ):
            raise ValueError("Neispravan smer pretrage.")

        # Izbegavamo dupliranje početnih entiteta.
        seeds = {}

        for match in entity_matches:

            entity_id = match.entity_id

            if entity_id not in self.entity_uri_map:
                continue

            seeds[entity_id] = self.entity_uri_map[entity_id]

        relationships = []

        visited_count = 0
        truncated = False

        # Sprečava dupliranje istih rezultata.
        seen_relationships = set()

        for seed_entity_id, seed_uri in seeds.items():

            queue = deque([
                (seed_uri, 0)
            ])

            visited = {
                seed_uri: 0
            }

            while queue:

                current_node, depth = queue.popleft()

                visited_count += 1

                if depth >= max_depth:
                    continue

                for (
                    subject,
                    predicate,
                    obj,
                    neighbor,
                    direction,
                ) in self._get_neighbors(
                    current_node,
                    directions
                ):

                    next_depth = depth + 1

                    relationship_key = (
                        seed_entity_id,
                        subject,
                        predicate,
                        obj,
                    )

                    if relationship_key not in seen_relationships:

                        if len(relationships) >= max_relationships:
                            truncated = True
                            break

                        relationship = TraversedRelationship(
                            seed_entity_id=seed_entity_id,

                            subject=subject,
                            predicate=predicate,
                            object=obj,

                            from_node=current_node,
                            to_node=neighbor,

                            direction=direction,
                            depth=next_depth,

                            assertions=self._get_assertions(
                                subject,
                                predicate,
                                obj,
                            ),
                        )

                        relationships.append(relationship)

                        seen_relationships.add(
                            relationship_key
                        )

                    # BFS: posećujemo suseda samo ako
                    # još nije posećen kraćim putem.
                    if neighbor not in visited:

                        if len(visited) >= max_nodes:
                            truncated = True
                            continue

                        visited[neighbor] = next_depth

                        queue.append(
                            (neighbor, next_depth)
                        )

                if truncated and len(relationships) >= max_relationships:
                    break

            if len(relationships) >= max_relationships:
                break

        return TraversalResult(
            seed_entity_ids=list(seeds.keys()),
            relationships=relationships,
            visited_nodes=visited_count,
            truncated=truncated,
        )
