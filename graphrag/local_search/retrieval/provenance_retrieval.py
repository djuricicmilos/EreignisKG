from __future__ import annotations

from rdflib import Graph, URIRef
from rdflib.namespace import PROV, RDF
from collections import defaultdict

from .models import RankedRelationship, ProvenanceRecord, RelationshipProvenance

class ProvenanceRetriever:

    def __init__(
        self,
        provenance_graph: Graph,
        ek_namespace: str,
    ):
        self.graph = provenance_graph

        self.EK = URIRef(ek_namespace)
        self.ASSERTION = URIRef(
            ek_namespace + "Assertion"
        )
        self.EVIDENCE_TEXT = URIRef(
            ek_namespace + "evidenceText"
        )
        self.VERIFICATION = URIRef(
            ek_namespace + "verification"
        )
        self.EXTRACTION_METHOD = URIRef(
            ek_namespace + "extractionMethod"
        )
        self.EVIDENCE_COUNT = URIRef(
            ek_namespace + "evidenceCount"
        )

        # Inicijalizacija indeksa za assertion ID-ove
        self.assertion_index = defaultdict(list)
        for s, p, o in self.graph:
            if (s, p, o) == (s, RDF.type, self.ASSERTION):
                self.assertion_index[(s, p, o)].append(s)

    @staticmethod
    def _first(
        graph: Graph,
        subject: URIRef,
        predicate: URIRef,
    ):
        """Vraća prvu pronađenu vrednost ili None."""

        return next(
            graph.objects(subject, predicate),
            None,
        )

    @staticmethod
    def _as_string(value) -> str | None:

        if value is None:
            return None

        return str(value)

    def _read_assertion(
        self,
        assertion_id: URIRef,
    ) -> ProvenanceRecord:

        g = self.graph

        source = self._first(
            g,
            assertion_id,
            PROV.wasDerivedFrom,
        )

        evidence_text = self._first(
            g,
            assertion_id,
            self.EVIDENCE_TEXT,
        )

        verification = self._first(
            g,
            assertion_id,
            self.VERIFICATION,
        )

        extraction_method = self._first(
            g,
            assertion_id,
            self.EXTRACTION_METHOD,
        )

        extraction_run = self._first(
            g,
            assertion_id,
            PROV.wasGeneratedBy,
        )

        extraction_run_label = None

        if isinstance(extraction_run, URIRef):

            extraction_run_label = self._first(
                g,
                extraction_run,
                URIRef(
                    "http://www.w3.org/2000/01/rdf-schema#label"
                ),
            )

        evidence_count = self._first(
            g,
            assertion_id,
            self.EVIDENCE_COUNT,
        )

        return ProvenanceRecord(
            assertion_id=assertion_id,
            source_uri=source,
            evidence_text=self._as_string(
                evidence_text
            ),
            verification=self._as_string(
                verification
            ),
            extraction_method=self._as_string(
                extraction_method
            ),
            extraction_run_uri=(
                extraction_run
                if isinstance(extraction_run, URIRef)
                else None
            ),
            extraction_run_label=self._as_string(
                extraction_run_label
            ),
            evidence_count=(
                int(evidence_count)
                if evidence_count is not None
                else None
            ),
        )

    def retrieve_one(
        self,
        ranked_relationship: RankedRelationship,
    ) -> RelationshipProvenance:

        relationship = ranked_relationship.relationship

        # Isti RDF triplet koji je zapisan
        # u glavnom grafu i provenance grafu.
        subject = relationship.subject
        predicate = relationship.predicate
        obj = relationship.object

        # Pronalazimo Assertion čvorove
        # koji opisuju baš ovu relaciju.
        matching_assertions = self.assertion_index.get(
            (subject, predicate, obj),
            [],
        )

        # Deterministički redosled rezultata.
        matching_assertions.sort(key=str)

        evidence = tuple(
            self._read_assertion(assertion_id)
            for assertion_id in matching_assertions
        )

        # evidence_count se čuva samo kada postoji
        # više dokaza nego što je pojedinačno sačuvano.
        declared_counts = [
            record.evidence_count
            for record in evidence
            if record.evidence_count is not None
        ]

        total_evidence_count = max(
            [len(evidence), *declared_counts]
        )

        return RelationshipProvenance(
            ranked_relationship=ranked_relationship,
            evidence=evidence,
            total_evidence_count=total_evidence_count,
        )

    def retrieve(
        self,
        ranked_relationships: list[RankedRelationship],
    ) -> list[RelationshipProvenance]:

        return [
            self.retrieve_one(relationship)
            for relationship in ranked_relationships
        ]
