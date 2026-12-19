
import json
import re
import unicodedata

from collections import defaultdict
from dataclasses import dataclass
from pathlib import Path

from rapidfuzz import fuzz, process


@dataclass
class EntityMatch:
    entity_id: str
    entity_type: str
    original_label: str
    matched_label: str
    language: str | None
    score: float
    match_type: str


class EntityResolver:

    LANGUAGE_PATTERN = re.compile(
        r"@([a-z]{2,3}(?:-[a-zA-Z0-9]+)*)$"
    )

    RENDERING_SEPARATOR = re.compile(r"\s*(?:→|->)\s*")

    def __init__(self, entities: list[dict]):

        self.entities = {
            entity["id"]: entity
            for entity in entities
        }

        # Normalizovana varijanta -> lista kandidata.
        self.label_index = defaultdict(list)

        # Svaki entitet može imati više indeksiranih varijanti.
        self._build_index()

        # Jedinstveni ključevi za fuzzy pretragu.
        self._label_keys = list(self.label_index.keys())

    @classmethod
    def from_json(cls, path: str | Path):

        with open(path, "r", encoding="utf-8") as file:
            entities = json.load(file)

        return cls(entities)

    @staticmethod
    def normalize_text(text: str) -> str:
        """
        Normalizuje tekst bez gubljenja semantički značajnih
        razlika u interpunkciji i dijakritičkim znacima.
        """

        text = unicodedata.normalize("NFC", text)
        text = " ".join(text.strip().split())

        return text.casefold()

    @classmethod
    def extract_language(cls, text: str):
        """
        Izdvaja jezičku oznaku na kraju teksta, npr. @de ili @en.
        """

        match = cls.LANGUAGE_PATTERN.search(text.strip())

        if match:
            return match.group(1).lower()

        return None

    @classmethod
    def strip_language(cls, text: str) -> str:
        """
        Uklanja jezičku oznaku sa kraja teksta.
        """

        return cls.LANGUAGE_PATTERN.sub("", text.strip())

    def _add_variant(
        self,
        entity: dict,
        text: str,
        language: str | None = None
    ):
        """
        Dodaje jednu pretraživu varijantu u indeks.
        """

        normalized = self.normalize_text(text)

        if not normalized:
            return

        candidate = {
            "entity_id": entity["id"],
            "entity_type": entity["type"],
            "original_label": entity["label"],
            "matched_label": text,
            "language": language
        }

        # Izbegavamo identične unose za isti entitet.
        if candidate not in self.label_index[normalized]:
            self.label_index[normalized].append(candidate)

    def _add_language_variant(self, entity: dict, text: str):
        """
        Dodaje originalnu varijantu i, ako postoji,
        varijantu bez jezičke oznake.
        """

        language = self.extract_language(text)

        # Originalni oblik, uključujući @de ili @en.
        self._add_variant(
            entity,
            text,
            language
        )

        # Oblik bez jezičke oznake.
        if language:
            stripped = self.strip_language(text)

            self._add_variant(
                entity,
                stripped,
                language
            )

    def _build_index(self):

        for entity in self.entities.values():

            entity_type = entity["type"]
            label = entity.get("label", "")

            if not label:
                continue

            # TermRendering: indeksiramo obe strane prevoda.
            if entity_type == "TermRendering":

                self._add_variant(entity, label)

                variants = self.RENDERING_SEPARATOR.split(label)

                for variant in variants:
                    if variant.strip():
                        self._add_language_variant(
                            entity,
                            variant.strip()
                        )

            # Term: indeksiramo original i oblik bez @language.
            elif entity_type == "Term":

                self._add_language_variant(entity, label)

            # Ostali entiteti: koristimo originalnu oznaku.
            else:

                self._add_variant(entity, label)

    def _to_match(
        self,
        candidate: dict,
        score: float,
        match_type: str
    ) -> EntityMatch:

        return EntityMatch(
            entity_id=candidate["entity_id"],
            entity_type=candidate["entity_type"],
            original_label=candidate["original_label"],
            matched_label=candidate["matched_label"],
            language=candidate["language"],
            score=score,
            match_type=match_type
        )

    def _filter_types(
        self,
        candidates: list[dict],
        entity_types: set[str] | None
    ) -> list[dict]:

        if entity_types is None:
            return candidates

        return [
            candidate
            for candidate in candidates
            if candidate["entity_type"] in entity_types
        ]

    def _exact_matches(
        self,
        query: str,
        entity_types: set[str] | None
    ) -> list[EntityMatch]:

        normalized = self.normalize_text(query)

        candidates = self.label_index.get(normalized, [])

        candidates = self._filter_types(
            candidates,
            entity_types
        )

        return [
            self._to_match(candidate, 100.0, "exact")
            for candidate in candidates
        ]

    def _fuzzy_matches(
        self,
        query: str,
        entity_types: set[str] | None,
        min_score: float,
        limit: int
    ) -> list[EntityMatch]:

        normalized = self.normalize_text(query)

        if not normalized:
            return []

        # Tražimo najbliže oznake među jedinstvenim ključevima.
        results = process.extract(
            normalized,
            self._label_keys,
            scorer=fuzz.ratio,
            score_cutoff=min_score,
            limit=max(limit * 10, 50)
        )

        # Jedan entitet može imati više sličnih varijanti.
        # Zadržavamo samo njegovo najbolje poklapanje.
        best_matches = {}

        for matched_key, score, _ in results:

            candidates = self.label_index[matched_key]

            candidates = self._filter_types(
                candidates,
                entity_types
            )

            for candidate in candidates:

                entity_id = candidate["entity_id"]

                match = self._to_match(
                    candidate,
                    float(score),
                    "fuzzy"
                )

                previous = best_matches.get(entity_id)

                if previous is None or match.score > previous.score:
                    best_matches[entity_id] = match

        return sorted(
            best_matches.values(),
            key=lambda match: match.score,
            reverse=True
        )[:limit]

    def _extract_mentions(
        self,
        query: str,
        min_mention_length: int = 2,
    ) -> list[tuple[str, int, int]]:
        normalized_query = self.normalize_text(query)

        if not normalized_query:
            return []

        # Mape normalizovanog teksta nazad na pozicije u pitanju.
        # Za sada koristimo normalizaciju koja čuva dužinu
        # karaktera osim promena whitespace-a i Unicode oblika.
        pattern = re.compile(
            r"(?<!\w)(?P<mention>.*?)(?!\w)",
            re.UNICODE
        )

        # Duže labele proveravamo pre kraćih.
        labels = sorted(
            (
                label
                for label in self.label_index
                if len(label) >= min_mention_length
            ),
            key=lambda label: (-len(label), label)
        )

        occupied = []
        mentions = []

        for label in labels:

            escaped_label = re.escape(label)

            label_pattern = re.compile(
                rf"(?<!\w){escaped_label}(?!\w)",
                re.UNICODE
            )

            for match in label_pattern.finditer(normalized_query):

                start, end = match.span()

                # Preskačemo poklapanje ako je njegova pozicija
                # već pokrivena dužom prepoznatom frazom.
                overlaps = any(
                    start < occupied_end and end > occupied_start
                    for occupied_start, occupied_end in occupied
                )

                if overlaps:
                    continue

                occupied.append((start, end))
                mentions.append(
                    (label, start, end)
                )

        return sorted(
            mentions,
            key=lambda item: item[1]
        )


    def resolve_query(
        self,
        query: str,
        entity_types: set[str] | None = None,
        limit_per_mention: int = 10,
        min_mention_length: int = 2,
    ) -> list[EntityMatch]:
        if not query or not query.strip():
            return []

        mentions = self._extract_mentions(
            query,
            min_mention_length=min_mention_length,
        )

        results = []
        seen = set()

        for mention, _, _ in mentions:

            candidates = self.label_index.get(mention, [])

            candidates = self._filter_types(
                candidates,
                entity_types
            )

            matches = [
                self._to_match(
                    candidate,
                    100.0,
                    "mention"
                )
                for candidate in candidates
            ]

            # Ograničenje se primenjuje za svako pominjanje.
            matches = matches[:limit_per_mention]

            for match in matches:

                key = (
                    match.entity_id,
                    mention
                )

                if key in seen:
                    continue

                seen.add(key)
                results.append(match)

        return results

    def resolve(
        self,
        query: str,
        entity_types: set[str] | None = None,
        fuzzy: bool = True,
        min_score: float = 80.0,
        limit: int = 10
    ) -> list[EntityMatch]:
        if not query or not query.strip():
            return []

        exact = self._exact_matches(
            query,
            entity_types
        )

        if exact:
            return exact[:limit]

        if not fuzzy:
            return []

        return self._fuzzy_matches(
            query,
            entity_types,
            min_score,
            limit
        )
