from dataclasses import dataclass
from rdflib import URIRef

@dataclass(frozen=True)
class AssertionEvidence:
    """
    Jedan dokaz za RDF relaciju.
    """
    assertion_id: URIRef
    source_uri: URIRef | None
    evidence_text: str | None
    verification: str | None
    extraction_method: str | None


@dataclass(frozen=True)
class TraversedRelationship:
    """
    RDF relacija pronađena tokom obilaska grafa.
    """
    seed_entity_id: str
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
    """
    Rezultat obilaska grafa za jedan ili više početnih entiteta.
    """
    seed_entity_ids: list[str]
    relationships: list[TraversedRelationship]
    visited_nodes: int
    truncated: bool

@dataclass(frozen=True)
class RankedRelationship:
    """
    RDF relacija obogaćena ocenom relevantnosti.
    """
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
