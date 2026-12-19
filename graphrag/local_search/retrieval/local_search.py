
from graphrag.local_search.retrieval.models import (
    RankedRelationship,
    RelationshipProvenance,
    LocalSearchSource,
    LocalSearchResult,
)


class LocalSearch:

    def __init__(
        self,
        max_relationships: int = 15,
        max_evidence_per_relationship: int = 3,
        max_total_evidence: int = 30,
        max_evidence_chars: int = 1500,
        max_context_chars: int = 12000,
    ):
        self.max_relationships = max_relationships
        self.max_evidence_per_relationship = (
            max_evidence_per_relationship
        )
        self.max_total_evidence = max_total_evidence
        self.max_evidence_chars = max_evidence_chars
        self.max_context_chars = max_context_chars

    # ---------------------------------------------------------
    # POMOCNE METODE
    # ---------------------------------------------------------

    @staticmethod
    def _relationship_key(relationship):
        """
        Jedinstveni ključ RDF relacije.
        """

        return (
            relationship.subject,
            relationship.predicate,
            relationship.object,
        )

    @staticmethod
    def _evidence_score(evidence):
        """
        Heuristička procena kvaliteta dokaza.
        """

        score = 0.0

        if evidence.evidence_text:
            score += 0.50

        if evidence.source_uri:
            score += 0.30

        if evidence.verification:
            score += 0.20

        return score

    @staticmethod
    def _uri_label(uri):
        """
        Pretvara URI u čitljiv naziv.
        """

        value = str(uri).rstrip("/#")

        if "/" in value:
            value = value.rsplit("/", 1)[-1]
        elif "#" in value:
            value = value.rsplit("#", 1)[-1]

        return value.replace("_", " ")

    # ---------------------------------------------------------
    # IZBOR DOKAZA
    # ---------------------------------------------------------

    def _select_evidence(
        self,
        ranked_relationships,
        provenance_by_key,
    ):
        """
        Bira dokaze za svaku rangiranu relaciju.

        Poštuje:
        - maksimalan broj dokaza po relaciji;
        - maksimalan ukupan broj dokaza;
        - preferiranje različitih izvora.

        Vraća filtrirane RelationshipProvenance objekte.
        """

        selected = []
        total_selected = 0
        truncated = False

        for ranked in ranked_relationships:

            relationship = ranked.relationship
            key = self._relationship_key(relationship)

            provenance = provenance_by_key.get(key)

            if provenance is None:
                continue

            evidence = sorted(
                provenance.evidence,
                key=self._evidence_score,
                reverse=True,
            )

            selected_for_relationship = []
            seen_sources = set()

            for record in evidence:

                if len(selected_for_relationship) >= (
                    self.max_evidence_per_relationship
                ):
                    truncated = True
                    break

                if total_selected >= self.max_total_evidence:
                    truncated = True
                    break

                source = (
                    str(record.source_uri)
                    if record.source_uri
                    else None
                )

                # Preferiramo različite izvore unutar relacije.
                if source and source in seen_sources:
                    continue

                selected_for_relationship.append(record)
                total_selected += 1

                if source:
                    seen_sources.add(source)

            if len(selected_for_relationship) < len(evidence):
                truncated = True

            selected.append(
                RelationshipProvenance(
                    ranked_relationship=provenance.ranked_relationship,
                    evidence=tuple(selected_for_relationship),
                    total_evidence_count=provenance.total_evidence_count,
                )
            )

        return selected, truncated

    # ---------------------------------------------------------
    # IZBOR IZVORA
    # ---------------------------------------------------------

    @staticmethod
    def _build_sources(provenance_results):
        """
        Formira listu jedinstvenih izvora.

        Svakom izvoru dodeljuje oznaku S1, S2...
        """

        sources = []
        source_ids = {}

        for item in provenance_results:

            for evidence in item.evidence:

                if not evidence.source_uri:
                    continue

                source_uri = str(evidence.source_uri)

                if source_uri in source_ids:
                    continue

                source_id = f"S{len(sources) + 1}"

                source_ids[source_uri] = source_id

                sources.append(
                    LocalSearchSource(
                        source_id=source_id,
                        source_uri=source_uri,
                    )
                )

        return sources, source_ids

    # ---------------------------------------------------------
    # FORMIRANJE KONTEKSTA
    # ---------------------------------------------------------

    def _build_context(
        self,
        relationships,
        provenance_by_key,
        source_ids,
    ):
        """
        Formira tekstualni kontekst za LLM.

        Koristi isključivo prethodno odabrane dokaze.
        """

        sections = []
        truncated = False

        for index, ranked in enumerate(
            relationships,
            start=1,
        ):

            relationship = ranked.relationship

            subject = self._uri_label(relationship.subject)
            predicate = self._uri_label(relationship.predicate)
            obj = self._uri_label(relationship.object)

            section = [
                f"Relationship {index}:",
                f"Subject: {subject}",
                f"Predicate: {predicate}",
                f"Object: {obj}",
                f"Relevance score: {ranked.total_score:.3f}",
            ]

            key = self._relationship_key(relationship)

            provenance = provenance_by_key.get(key)

            if provenance:

                for evidence_index, evidence in enumerate(
                    provenance.evidence,
                    start=1,
                ):

                    evidence_text = evidence.evidence_text

                    source_uri = (
                        str(evidence.source_uri)
                        if evidence.source_uri
                        else None
                    )

                    source_id = (
                        source_ids.get(source_uri)
                        if source_uri
                        else None
                    )

                    if not evidence_text and not source_id:
                        continue

                    section.append(
                        f"Evidence {evidence_index}:"
                    )

                    if evidence_text:

                        if len(evidence_text) > self.max_evidence_chars:
                            evidence_text = evidence_text[
                                :self.max_evidence_chars
                            ] + "..."
                            truncated = True

                        section.append(
                            f"Text: {evidence_text}"
                        )

                    if source_id:
                        section.append(
                            f"Source: [{source_id}]"
                        )

                    if evidence.verification:
                        section.append(
                            f"Verification: {evidence.verification}"
                        )

            section_text = "\n".join(section)

            candidate = "\n\n".join(
                sections + [section_text]
            )

            if len(candidate) > self.max_context_chars:
                truncated = True
                break

            sections.append(section_text)

        return "\n\n".join(sections), truncated

    # ---------------------------------------------------------
    # GLAVNA METODA
    # ---------------------------------------------------------

    def search(
        self,
        ranked_relationships: list[RankedRelationship],
        provenance_results: list[RelationshipProvenance],
    ) -> LocalSearchResult:

        # 1. Ograničavanje broja rangiranih relacija.

        selected_relationships = ranked_relationships[
            :self.max_relationships
        ]

        relationship_truncated = (
            len(ranked_relationships) > len(selected_relationships)
        )

        # 2. Indeksiranje provenance podataka.

        provenance_by_key = {}

        for item in provenance_results:

            key = self._relationship_key(
                item.ranked_relationship.relationship
            )

            provenance_by_key[key] = item

        # 3. Izbor dokaza.

        selected_provenance, evidence_truncated = (
            self._select_evidence(
                selected_relationships,
                provenance_by_key,
            )
        )

        # 4. Formiranje liste jedinstvenih izvora.

        sources, source_ids = self._build_sources(
            selected_provenance
        )

        # 5. Indeksiranje filtriranih provenance podataka.

        selected_provenance_by_key = {}

        for item in selected_provenance:

            key = self._relationship_key(
                item.ranked_relationship.relationship
            )

            selected_provenance_by_key[key] = item

        # 6. Formiranje konteksta.

        context, context_truncated = self._build_context(
            selected_relationships,
            selected_provenance_by_key,
            source_ids,
        )

        # 7. Konačni rezultat.

        return LocalSearchResult(
            context=context,
            relationships=tuple(selected_provenance),
            sources=tuple(sources),
            truncated=(
                relationship_truncated
                or evidence_truncated
                or context_truncated
            ),
        )
