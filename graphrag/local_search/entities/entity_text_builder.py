"""EntityTextBuilder: za jedan entitet iz grafa pravi tekst koji se embeduje.

Ovo je ulazna tačka za rad sa jednim entitetom (provera, debagovanje,
ažuriranje jednog pojma). Za ceo graf koristi `build_all`, koji radi grupnim
upitima; petnaest hiljada pojedinačnih upita nad rdflib-om trajalo bi satima.

Koraci iz `build` odgovaraju delovima modula:
  entity_type   rdf:type -> vrsta entiteta (Concept, Person, ...)
  izdvajanje    extract.py: oznake, prevodi, veze, leksikoni (profil)
  formatiranje  textbuild.py: profil -> tekst po šablonu
"""
from __future__ import annotations

from graphrag.graph import PREFIXES, GraphSource
from graphrag.local_search.entities.entity_extractor import (
    _TYPE_MAP,
    extract_biblio_profiles,
    extract_concept_profiles,
    extract_entities,
)
from graphrag.local_search.models import ALL_KINDS, BIBLIO_KINDS, CONCEPT, EntityRecord
from graphrag.local_search.text.build_text import biblio_text, concept_text

EK = "https://beyng.com/kg/ontology#"

class EntityTextBuilder:
    def __init__(self, source: GraphSource):
        self.source = source

    def entity_type(self, uri: str) -> str | None:
        """Vrsta entiteta koju modul indeksira, ili None (npr. Term, WebPage).
        Kada entitet ima više tipova, bira se najspecifičniji."""
        rows = self.source.select(PREFIXES + f"SELECT ?t WHERE {{ <{uri}> a ?t }}")
        types = {r["t"].removeprefix(EK) for r in rows}
        if CONCEPT in types:
            return CONCEPT
        known = [(_TYPE_MAP[t][2], _TYPE_MAP[t][0]) for t in types if t in _TYPE_MAP]
        return max(known)[1] if known else None

    def build(self, uri: str) -> EntityRecord | None:
        """EntityRecord za jedan entitet, ili None ako nije indeksirana vrsta
        ili nema ni jednu oznaku."""
        kind = self.entity_type(uri)
        if kind == CONCEPT:
            profiles = extract_concept_profiles(self.source, only=uri)
            if not profiles or not (text := concept_text(profiles[0])):
                return None
            p = profiles[0]
            return EntityRecord(p.iri, CONCEPT, p.label, p.lang, text, {"n_pages": p.n_pages})
        if kind in BIBLIO_KINDS:
            # Osoba zna svoja dela preko obrnutih veza, pa se profili
            # sastavljaju iz svih bibliografskih entiteta (njih je nekoliko hiljada).
            for p in extract_biblio_profiles(self.source, {kind}):
                if p.iri == uri:
                    return EntityRecord(
                        p.iri, p.kind, p.label, (p.fields.get("language") or [""])[0],
                        biblio_text(p), {"subtype": p.subtype} if p.subtype else {},
                    )
        return None

    def build_all(self, kinds=ALL_KINDS) -> list[EntityRecord]:
        return extract_entities(self.source, kinds)