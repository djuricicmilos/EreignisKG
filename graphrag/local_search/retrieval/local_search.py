"""LocalSearch: od rangiranih relacija sa dokazima sklapa kontekst za LLM.

Relacije istog čvora i iste veze se spajaju u jednu liniju (npr. petnaest
alternativnih izraza jednog pojma je jedna linija sa nabrajanjem), pa
kontekst ne troši mesto na ponavljanje. Redosled linija prati ocenu prve
(najbolje rangirane) relacije u grupi.

Svaki dokazni isečak ima oznaku izvora [S1], [S2]...; spisak izvora (URL
stranica) je na kraju. Tako odgovor može da se potkrepi izvorom.

Granice (sve se menjaju kroz konstruktor):
  max_relationships             najviše linija (grupa relacija) u kontekstu
  max_objects_per_line          najviše nabrojanih objekata u jednoj liniji
  max_evidence_per_relationship najviše dokaza uz jednu liniju
  max_total_evidence            najviše dokaza u celom kontekstu
  max_evidence_chars            najveća dužina jednog isečka
  max_context_chars             najveća dužina celog konteksta (zajedno sa
                                spiskom izvora); linija koja ne staje se
                                ne uključuje, a `truncated` se postavlja

Dokazi dolaze već poređani od najpouzdanijih (ProvenanceRetriever). Isti
tekst se ne ponavlja u kontekstu, a uz jednu liniju se preferiraju
različiti izvori.
"""
from __future__ import annotations

import re
from typing import Callable, Iterable

from rdflib import URIRef
from urllib.parse import unquote

from graphrag.local_search.models import (
    LocalSearchResult,
    LocalSearchSource,
    ProvenanceRecord,
    RelationshipProvenance,
)
from graphrag.local_search.predicates import predicate_text

_WS = re.compile(r"\s+")


class LocalSearch:
    def __init__(
        self,
        max_relationships: int = 15,
        max_objects_per_line: int = 8,
        max_evidence_per_relationship: int = 2,
        max_total_evidence: int = 30,
        max_evidence_chars: int = 400,
        max_context_chars: int = 6000,
    ):
        for name, value in (
            ("max_relationships", max_relationships),
            ("max_objects_per_line", max_objects_per_line),
            ("max_evidence_per_relationship", max_evidence_per_relationship),
            ("max_total_evidence", max_total_evidence),
            ("max_evidence_chars", max_evidence_chars),
            ("max_context_chars", max_context_chars),
        ):
            if value < 1:
                raise ValueError(f"{name} mora biti >= 1")
        self.max_relationships = max_relationships
        self.max_objects_per_line = max_objects_per_line
        self.max_evidence_per_relationship = max_evidence_per_relationship
        self.max_total_evidence = max_total_evidence
        self.max_evidence_chars = max_evidence_chars
        self.max_context_chars = max_context_chars

    # -- grupisanje --------------------------------------------------
    @staticmethod
    def _group(results: list[RelationshipProvenance]) -> list[list[RelationshipProvenance]]:
        """Grupe (čvor, veza) redom kojim se prvi put pojave u rangiranju."""
        groups: dict[tuple[str, str], list[RelationshipProvenance]] = {}
        for item in results:
            rel = item.ranked_relationship.relationship
            groups.setdefault((str(rel.subject), str(rel.predicate)), []).append(item)
        return list(groups.values())

    def _head(self, group: list[RelationshipProvenance], label: Callable[[URIRef], str]) -> str:
        first = group[0].ranked_relationship.relationship
        objects, seen = [], set()
        for item in group:
            text = label(item.ranked_relationship.relationship.object)
            if text.casefold() not in seen:
                seen.add(text.casefold())
                objects.append(text)
        shown = objects[: self.max_objects_per_line]
        rest = len(objects) - len(shown)
        tail = f"; … (još {rest})" if rest > 0 else ""
        return f"{label(first.subject)} — {predicate_text(first.predicate)} — " + "; ".join(shown) + tail

    # -- dokazi ------------------------------------------------------
    def _clip(self, text: str) -> str:
        text = _WS.sub(" ", text).strip()
        if len(text) <= self.max_evidence_chars:
            return text
        return text[: self.max_evidence_chars].rsplit(" ", 1)[0].rstrip(",;:") + "…"

    def _select(self, evidence: Iterable[ProvenanceRecord], used_texts: set[str], budget: int):
        """[(izvor, tekst, verifikacija)] za jednu liniju."""
        chosen, sources = [], set()
        for ev in evidence:
            if len(chosen) >= min(self.max_evidence_per_relationship, budget):
                break
            if not ev.evidence_text or ev.source_uri is None:
                continue
            text = self._clip(ev.evidence_text)
            if text.casefold() in used_texts or str(ev.source_uri) in sources:
                continue
            sources.add(str(ev.source_uri))
            chosen.append((str(ev.source_uri), text, ev.verification))
        return chosen

    # -- prikaz ------------------------------------------------------
    @staticmethod
    def _render(blocks: list[tuple[str, list]], source_ids: dict[str, str]) -> str:
        lines = ["Relacije iz grafa znanja (od najrelevantnije):"]
        for n, (head, evidence) in enumerate(blocks, 1):
            lines.append(f"[{n}] {head}")
            for uri, text, verification in evidence:
                mark = f" ({verification})" if verification else ""
                lines.append(f'    [{source_ids[uri]}] "{text}"{mark}')
        if source_ids:
            lines.append("")
            lines.append("Izvori:")
            lines.extend(f"[{sid}] {unquote(uri)}" for uri, sid in source_ids.items())
        return "\n".join(lines)

    # -- sklapanje ---------------------------------------------------
    def build(
        self,
        provenance_results: list[RelationshipProvenance],
        label: Callable[[URIRef], str],
    ) -> LocalSearchResult:
        """`label` daje čitljivu oznaku čvora (RelationshipRanker.label)."""
        groups = self._group(provenance_results)
        blocks: list[tuple[str, list]] = []
        source_ids: dict[str, str] = {}
        used_texts: set[str] = set()
        included: list[RelationshipProvenance] = []
        total = 0
        truncated = len(groups) > self.max_relationships

        for group in groups[: self.max_relationships]:
            head = self._head(group, label)
            evidence = self._select(
                (e for item in group for e in item.evidence), used_texts, self.max_total_evidence - total
            )

            trial_ids = dict(source_ids)
            for uri, _, _ in evidence:
                trial_ids.setdefault(uri, f"S{len(trial_ids) + 1}")
            if blocks and len(self._render(blocks + [(head, evidence)], trial_ids)) > self.max_context_chars:
                truncated = True
                break

            blocks.append((head, evidence))
            source_ids = trial_ids
            used_texts.update(text.casefold() for _, text, _ in evidence)
            total += len(evidence)
            included.extend(group)

        context = self._render(blocks, source_ids) if blocks else ""
        return LocalSearchResult(
            context=context,
            relationships=tuple(included),
            sources=tuple(LocalSearchSource(sid, uri) for uri, sid in source_ids.items()),
            truncated=truncated,
        )