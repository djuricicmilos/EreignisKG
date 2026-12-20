"""ProvenanceRetriever: uz svaku rangiranu relaciju vraća dokaze (tvrdnje).

Traversal je već našao tvrdnje za svaku relaciju (`relationship.assertions`).
Ovde se jednim grupnim upitom za sve rangirane relacije dodaje ono što
traversal ne čita: pokretanje ekstrakcije (prov:wasGeneratedBy + oznaka)
i ek:evidenceCount.

Dokazi se redaju od najpouzdanijih: ek:verification "exact", pa
"normalized", pa "url", pa ostalo; unutar iste vrednosti po IRI-ju.
"""
from __future__ import annotations

from rdflib import URIRef

from graphrag.graph import PREFIXES, GraphSource
from graphrag.local_search.models import (
    AssertionEvidence,
    ProvenanceRecord,
    RankedRelationship,
    RelationshipProvenance,
)

VERIFICATION_ORDER = {"exact": 0, "normalized": 1, "url": 2}
_BATCH = 100


class ProvenanceRetriever:
    def __init__(self, source: GraphSource):
        self.source = source

    def _run_info(self, assertion_ids: list[str]) -> dict[str, dict]:
        """{assertion_iri: {run, run_label, count}}"""
        info: dict[str, dict] = {}
        ids = sorted(set(assertion_ids))
        for i in range(0, len(ids), _BATCH):
            values = " ".join(f"<{a}>" for a in ids[i : i + _BATCH])
            rows = self.source.select(
                PREFIXES
                + f"""SELECT ?a ?run ?runLabel ?cnt WHERE {{
                  VALUES ?a {{ {values} }}
                  OPTIONAL {{ ?a prov:wasGeneratedBy ?run . OPTIONAL {{ ?run rdfs:label ?runLabel }} }}
                  OPTIONAL {{ ?a ek:evidenceCount ?cnt }}
                }}""",
                prov=True,
            )
            for r in sorted(rows, key=lambda r: (r["a"], r.get("run", ""), r.get("runLabel", ""))):
                info.setdefault(r["a"], r)
        return info

    @staticmethod
    def _record(evidence: AssertionEvidence, info: dict) -> ProvenanceRecord:
        try:
            count = int(float(info["cnt"])) if info.get("cnt") is not None else None
        except ValueError:
            count = None
        return ProvenanceRecord(
            assertion_id=evidence.assertion_id,
            source_uri=evidence.source_uri,
            evidence_text=evidence.evidence_text,
            verification=evidence.verification,
            extraction_method=evidence.extraction_method,
            extraction_run_uri=URIRef(info["run"]) if info.get("run") else None,
            extraction_run_label=info.get("runLabel"),
            evidence_count=count,
        )

    @staticmethod
    def _order(record: ProvenanceRecord) -> tuple:
        return (VERIFICATION_ORDER.get(record.verification or "", 3), str(record.assertion_id))

    def retrieve(self, ranked: list[RankedRelationship]) -> list[RelationshipProvenance]:
        ids = [str(a.assertion_id) for r in ranked for a in r.relationship.assertions]
        info = self._run_info(ids) if ids else {}
        out = []
        for r in ranked:
            records = sorted(
                (self._record(a, info.get(str(a.assertion_id), {})) for a in r.relationship.assertions),
                key=self._order,
            )
            # ek:evidenceCount je ukupan broj dokaza kada nisu svi sačuvani pojedinačno.
            declared = [x.evidence_count for x in records if x.evidence_count is not None]
            out.append(RelationshipProvenance(
                ranked_relationship=r,
                evidence=tuple(records),
                total_evidence_count=max([len(records), *declared]),
            ))
        return out

    def retrieve_one(self, ranked: RankedRelationship) -> RelationshipProvenance:
        return self.retrieve([ranked])[0]