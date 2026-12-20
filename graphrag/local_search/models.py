from __future__ import annotations

from dataclasses import dataclass, field
from rdflib import URIRef
import hashlib
import uuid

@dataclass(frozen=True)
class AssertionEvidence:
    assertion_id: URIRef
    source_uri: URIRef | None
    evidence_text: str | None
    verification: str | None
    extraction_method: str | None

@dataclass(frozen=True)
class TraversedRelationship:
    seed_iri: str
    subject: URIRef
    predicate: URIRef
    object: URIRef

    from_node: URIRef
    to_node: URIRef

    direction: str
    depth: int

    assertions: tuple[AssertionEvidence, ...]

@dataclass
class TraversalResult:
    seed_iris: list[str]
    relationships: list[TraversedRelationship]
    visited_nodes: int
    truncated: bool

@dataclass(frozen=True)
class RankedRelationship:
    relationship: TraversedRelationship
    total_score: float
    semantic_score: float
    proximity_score: float
    evidence_score: float

@dataclass(frozen=True)
class ProvenanceRecord:
    assertion_id: URIRef
    source_uri: URIRef | None
    evidence_text: str | None
    verification: str | None
    extraction_method: str | None
    extraction_run_uri: URIRef | None
    extraction_run_label: str | None
    evidence_count: int | None

@dataclass(frozen=True)
class RelationshipProvenance:
    ranked_relationship: RankedRelationship
    evidence: tuple[ProvenanceRecord, ...]
    total_evidence_count: int

@dataclass(frozen=True)
class LocalSearchSource:
    source_id: str
    source_uri: str


@dataclass(frozen=True)
class LocalSearchResult:
    context: str
    relationships: tuple[RelationshipProvenance, ...]
    sources: tuple[LocalSearchSource, ...]
    truncated: bool

CONCEPT = "Concept"
BIBLIO_KINDS = ("Work", "WorkTranslation", "Publication", "Person")
ALL_KINDS = (CONCEPT,) + BIBLIO_KINDS

_ID_NS = uuid.UUID("6d1f0a52-3c7e-4c1e-9d55-1b3a7c0e5e11")

def point_id(iri: str) -> str:
    return str(uuid.uuid5(_ID_NS, iri))

@dataclass(frozen=True)
class EntityRecord:
    iri: str
    kind: str
    label: str
    lang: str
    text: str
    meta: dict = field(default_factory=dict, compare=False)

    @property
    def point_id(self) -> str:
        return point_id(self.iri)

    @property
    def text_hash(self) -> str:
        return hashlib.sha256(self.text.encode("utf-8")).hexdigest()[:20]

    def payload(self) -> dict:
        return {
            "iri": self.iri,
            "kind": self.kind,
            "label": self.label,
            "lang": self.lang,
            "text": self.text,
            "text_hash": self.text_hash,
            **self.meta,
        }

@dataclass
class EntityHit:
    iri: str
    kind: str
    label: str
    lang: str
    score: float
    text: str = ""
    payload: dict = field(default_factory=dict, repr=False)