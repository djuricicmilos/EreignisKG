from __future__ import annotations

import re

import numpy as np

from rdflib import Graph, URIRef
from rdflib.namespace import RDFS, SKOS

from sentence_transformers import SentenceTransformer

from .models import (
    RankedRelationship,
    TraversalResult,
)

class RelationshipRanker:

    DEFAULT_MODEL = (
        "sentence-transformers/"
        "paraphrase-multilingual-MiniLM-L12-v2"
    )

    def __init__(
        self,
        graph: Graph,
        entities: dict[str, dict],
        uri_entity_map: dict[URIRef, str],
        model_name: str = DEFAULT_MODEL,
        semantic_weight: float = 0.70,
        proximity_weight: float = 0.15,
        evidence_weight: float = 0.15,
        model=None,
    ):
        self.graph = graph
        self.entities = entities
        self.uri_entity_map = uri_entity_map

        self.model_name = model_name
        self.model = model

        self.weights = {
            "semantic": semantic_weight,
            "proximity": proximity_weight,
            "evidence": evidence_weight,
        }

        self._validate_weights()

    # --------------------------------------------------
    # VALIDACIJA
    # --------------------------------------------------

    def _validate_weights(self):

        if any(
            weight < 0
            for weight in self.weights.values()
        ):
            raise ValueError(
                "Težine ne mogu biti negativne."
            )

        total = sum(self.weights.values())

        if not np.isclose(total, 1.0):
            raise ValueError(
                "Zbir težina mora biti jednak 1.0."
            )

    # --------------------------------------------------
    # MODEL
    # --------------------------------------------------

    def _get_model(self):

        if self.model is None:

            self.model = SentenceTransformer(
                self.model_name
            )

        return self.model

    # --------------------------------------------------
    # LABEL RETRIEVAL
    # --------------------------------------------------

    def _get_entity_label(
        self,
        uri: URIRef,
    ) -> str:

        """
        Pokušava da pronađe čitljivu oznaku RDF entiteta.

        Prioritet:
            1. rdfs:label
            2. skos:prefLabel
            3. entities.json
            4. URI lokalni deo
        """

        for predicate in (
            RDFS.label,
            SKOS.prefLabel,
        ):

            labels = list(
                self.graph.objects(uri, predicate)
            )

            if labels:

                return str(labels[0])

        entity_id = self.uri_entity_map.get(uri)

        if entity_id:

            entity = self.entities.get(entity_id)

            if entity:

                label = entity.get("label")

                if label:
                    return self._clean_label(label)

        return self._local_name(uri)

    @staticmethod
    def _clean_label(label: str) -> str:

        # Uklanja samo završnu jezičku oznaku.
        return re.sub(
            r"@[a-z]{2,3}(?:-[a-zA-Z0-9]+)*$",
            "",
            label.strip()
        )

    @staticmethod
    def _local_name(uri: URIRef) -> str:

        value = str(uri)

        return re.split(
            r"[/#]",
            value
        )[-1]

    @staticmethod
    def _format_predicate(predicate: URIRef) -> str:

        """
        Pretvara URI predikata u čitljiv naziv.
        """

        local_name = RelationshipRanker._local_name(
            predicate
        )

        # Razdvaja camelCase.
        local_name = re.sub(
            r"([a-z])([A-Z])",
            r"\1 \2",
            local_name
        )

        return local_name.replace("_", " ")

    # --------------------------------------------------
    # RELATIONSHIP TEXT
    # --------------------------------------------------

    def _relationship_to_text(
        self,
        relationship,
    ) -> str:

        """
        Pravi tekstualnu reprezentaciju relacije
        koju ćemo koristiti za semantičko poređenje.
        """

        subject = self._get_entity_label(
            relationship.subject
        )

        predicate = self._format_predicate(
            relationship.predicate
        )

        obj = self._get_entity_label(
            relationship.object
        )

        parts = [
            f"Subject: {subject}.",
            f"Relationship: {predicate}.",
            f"Object: {obj}.",
        ]

        # Dodajemo najviše dva tekstualna dokaza.
        evidence_texts = [
            assertion.evidence_text
            for assertion in relationship.assertions
            if assertion.evidence_text
        ][:2]

        for evidence in evidence_texts:

            # Ograničavamo dužinu dokaza.
            evidence = evidence[:500]

            parts.append(
                f"Evidence: {evidence}"
            )

        return " ".join(parts)

    # --------------------------------------------------
    # SEMANTIC SIMILARITY
    # --------------------------------------------------

    def _semantic_scores(
        self,
        query: str,
        relationship_texts: list[str],
    ) -> list[float]:

        """
        Računa cosine similarity između pitanja
        i tekstualnih reprezentacija relacija.
        """

        model = self._get_model()

        texts = [
            query,
            *relationship_texts,
        ]

        embeddings = model.encode(
            texts,
            normalize_embeddings=True,
            convert_to_numpy=True,
            show_progress_bar=False,
        )

        query_embedding = embeddings[0]
        relationship_embeddings = embeddings[1:]

        scores = np.dot(
            relationship_embeddings,
            query_embedding
        )

        # Cosine similarity je u [-1, 1].
        # Negativne vrednosti ograničavamo na 0.
        scores = np.clip(
            scores,
            0.0,
            1.0
        )

        return scores.tolist()

    # --------------------------------------------------
    # GRAPH PROXIMITY
    # --------------------------------------------------

    @staticmethod
    def _proximity_score(depth: int) -> float:

        if depth < 1:
            return 1.0

        return 1.0 / depth

    # --------------------------------------------------
    # EVIDENCE SUPPORT
    # --------------------------------------------------

    @staticmethod
    def _evidence_score(
        relationship,
    ) -> float:

        assertions = relationship.assertions

        if not assertions:
            return 0.0

        count_score = min(
            len(assertions) / 3.0,
            1.0
        )

        text_count = sum(
            bool(assertion.evidence_text)
            for assertion in assertions
        )

        text_score = text_count / len(assertions)

        return (
            0.60 * count_score
            + 0.40 * text_score
        )

    # --------------------------------------------------
    # FINAL SCORE
    # --------------------------------------------------

    def _calculate_score(
        self,
        semantic_score: float,
        proximity_score: float,
        evidence_score: float,
    ) -> float:

        score = (
            self.weights["semantic"] * semantic_score
            + self.weights["proximity"] * proximity_score
            + self.weights["evidence"] * evidence_score
        )

        return float(score)

    # --------------------------------------------------
    # RANKING
    # --------------------------------------------------

    def rank(
        self,
        query: str,
        traversal_result: TraversalResult,
        top_k: int = 20,
        min_score: float = 0.0,
    ) -> list[RankedRelationship]:

        """
        Rangira relacije iz GraphTraversal rezultata.

        Args:
            query:
                Originalno korisničko pitanje.

            traversal_result:
                Rezultat GraphTraversal-a.

            top_k:
                Maksimalan broj rezultata.

            min_score:
                Minimalna prihvatljiva ukupna ocena.
        """

        if not query or not query.strip():
            return []

        if top_k < 1:
            raise ValueError(
                "top_k mora biti >= 1."
            )

        if not 0.0 <= min_score <= 1.0:
            raise ValueError(
                "min_score mora biti između 0 i 1."
            )

        relationships = traversal_result.relationships

        if not relationships:
            return []

        # 1. Formiranje tekstualnih reprezentacija.
        relationship_texts = [
            self._relationship_to_text(relationship)
            for relationship in relationships
        ]

        # 2. Semantička sličnost.
        semantic_scores = self._semantic_scores(
            query,
            relationship_texts
        )

        ranked = []

        # 3. Kombinovanje svih kriterijuma.
        for relationship, semantic_score in zip(
            relationships,
            semantic_scores,
        ):

            proximity_score = self._proximity_score(
                relationship.depth
            )

            evidence_score = self._evidence_score(
                relationship
            )

            total_score = self._calculate_score(
                semantic_score=semantic_score,
                proximity_score=proximity_score,
                evidence_score=evidence_score,
            )

            if total_score < min_score:
                continue

            ranked.append(
                RankedRelationship(
                    relationship=relationship,

                    total_score=total_score,
                    semantic_score=semantic_score,
                    proximity_score=proximity_score,
                    evidence_score=evidence_score,
                )
            )

        # 4. Sortiranje od najrelevantnije ka najmanje relevantnoj.
        ranked.sort(
            key=lambda item: item.total_score,
            reverse=True
        )

        return ranked[:top_k]
