"""Entity Extractor: iz RDF grafa izdvaja entitete i sve što je potrebno
da se od njih sastavi tekstualni opis.

Čita se preko `GraphSource` (rdflib lokalno ili Fuseki/GraphDB), kao i
ostatak GraphRAG sloja. Upiti su grupni -- jedan po vrsti podataka za
SVE entitete -- jer bi 15.000 pojedinačnih upita nad rdflib-om trajalo
satima.

Dve stvari o grafu koje ovaj kod uzima u obzir, a lako ih je prevideti:

  * `ekg/rdf_build.py` upisuje samo najspecifičniji tip (ek:GAVolume,
    ne i ek:Publication) i ne učitava ontologiju, pa nema zaključivanja
    o podklasama. Zato se podklase navode eksplicitno.
  * `GraphSource.select` vraća samo vrednosti, bez jezičke oznake. Jezik
    oznake zato tražimo izrazom LANG(?x).
"""
from __future__ import annotations

import logging
import re
import time
from collections import Counter, defaultdict
from dataclasses import dataclass, field
from urllib.parse import unquote

from graphrag.graph import PREFIXES, GraphSource
from graphrag.local_search.models import ALL_KINDS, BIBLIO_KINDS, CONCEPT, EntityRecord
from graphrag.local_search.text.build_text import biblio_text, concept_text

log = logging.getLogger(__name__)

LABEL_ROLES = ("pref", "alt", "hidden")
RELATIONS = ("dist", "deriv", "var")
_LANG_RE = re.compile(r"[a-z]{2,3}")


# ---------------------------------------------------------------------
#  Pojmovi
# ---------------------------------------------------------------------
@dataclass
class ConceptProfile:
    iri: str
    label: str = ""
    lang: str = ""
    labels: dict[str, list[tuple[str, str]]] = field(
        default_factory=lambda: {r: [] for r in LABEL_ROLES}
    )
    renderings: Counter = field(default_factory=Counter)        # (oblik, jezik) -> broj
    related: dict[str, list[tuple[str, str]]] = field(
        default_factory=lambda: {r: [] for r in RELATIONS}
    )
    lexicon: list[str] = field(default_factory=list)
    n_pages: int = 0


Q_CONCEPT_LABELS = """
SELECT ?c ?cl ?role ?l (LANG(?l) AS ?lang) WHERE {
  {scope}?c a ek:Concept .
  OPTIONAL { ?c rdfs:label ?cl }
  OPTIONAL {
    { ?c skos:prefLabel ?l   . BIND("pref" AS ?role) } UNION
    { ?c skos:altLabel ?l    . BIND("alt" AS ?role) }  UNION
    { ?c skos:hiddenLabel ?l . BIND("hidden" AS ?role) }
  }
}
"""

# Prevodna rešenja i veze među izrazima. Ranije je to bio jedan veliki upit
# (pojam + izraz + prevodno rešenje + ciljni izraz); rdflib takve upite ne
# optimizuje i radi ih kao ugnježdene petlje, pa su trajali satima. Zato su
# ovde četiri jednostavna upita, a spajanje se radi u Pythonu (rečnici).
Q_CONCEPT_TERMS = """
SELECT ?c ?src WHERE {
  {scope}?c a ek:Concept .
  ?c skosxl:prefLabel|skosxl:altLabel|skosxl:hiddenLabel ?src .
}
"""

Q_RENDERING_EDGES = """
SELECT ?src ?tgt WHERE {
  ?r a ek:TermRendering ; ek:sourceTerm ?src ; ek:targetTerm ?tgt .
}
"""

Q_TERM_FORMS = """
SELECT ?t ?f (LANG(?f) AS ?lang) WHERE { ?t skosxl:literalForm ?f }
"""

# Razlikovanja i izvođenja među izrazima (ek:distinguishedFrom je simetrično
# svojstvo, ali se u grafu može nalaziti samo u jednom smeru).
Q_TERM_RELATIONS = """
SELECT ?src ?rel ?o WHERE {
  { ?src ek:distinguishedFrom ?o . BIND("dist" AS ?rel) } UNION
  { ?o ek:distinguishedFrom ?src . BIND("dist" AS ?rel) } UNION
  { ?src ek:derivedFrom ?o       . BIND("deriv" AS ?rel) } UNION
  { ?src ek:variantOf ?o         . BIND("var" AS ?rel) }
}
"""

Q_LEXICON = """
SELECT ?c ?pl ?al WHERE {
  {scope}?e a ek:LexiconEntry ; ek:describesConcept ?c .
  OPTIONAL { ?e ek:entryOf ?pub . ?pub rdfs:label ?pl }
  OPTIONAL { ?e ek:hasAuthor ?a . ?a rdfs:label ?al }
}
"""

Q_PAGE_COUNT = """
SELECT ?c (COUNT(DISTINCT ?p) AS ?n) WHERE {
  {scope}?p ek:discussesConcept ?c .
} GROUP BY ?c
"""


def _lang_from_iri(iri: str) -> str:
    """IRI pojma je .../concept/<jezik>/<slug> (isto pravilo kao u
    graph.ConceptLinker). Vrednost se proverava, da slug ne bi bio
    pogrešno uzet za jezik."""
    if "concept/" not in iri:
        return ""
    cand = iri.rsplit("concept/", 1)[-1].split("/")[0]
    return cand if _LANG_RE.fullmatch(cand) else ""


def _iri_tail(iri: str) -> str:
    return unquote(iri.rstrip("/").rsplit("/", 1)[-1]).replace("_", " ")


def _scope(only: str | None) -> str:
    """VALUES klauzula koja suzava upit na jedan pojam (None = svi)."""
    if only is None:
        return ""
    if any(c in only for c in '<>" \n\t{}'):
        raise ValueError(f"neispravan IRI: {only!r}")
    return f"VALUES ?c {{ <{only}> }}\n  "


def _select(source: GraphSource, query: str, scope: str = "") -> list[dict]:
    """Izvršava upit i beleži trajanje, da se vidi koji upit je spor."""
    name = query.strip().split("WHERE")[0].strip()[:70]
    log.info("upit: %s ...", name)
    t0 = time.time()
    rows = source.select(PREFIXES + query.replace("{scope}", scope))
    log.info("  %d redova, %.1fs", len(rows), time.time() - t0)
    return rows


def extract_concept_profiles(source: GraphSource, only: str | None = None) -> list[ConceptProfile]:
    """Profili svih pojmova ili samo jednog (`only` = IRI pojma)."""
    profiles: dict[str, ConceptProfile] = {}
    scope = _scope(only)

    for r in _select(source, Q_CONCEPT_LABELS, scope):
        p = profiles.setdefault(r["c"], ConceptProfile(r["c"]))
        if r.get("cl") and not p.label:
            p.label = r["cl"]
        if r.get("l") and r.get("role") in p.labels:
            p.labels[r["role"]].append((r["l"], r.get("lang", "")))

    # Izrazi pojma, pa prevodna rešenja i veze tih izraza; spajanje u Pythonu.
    concept_terms = {(r["c"], r["src"]) for r in _select(source, Q_CONCEPT_TERMS, scope) if r["c"] in profiles}

    forms: dict[str, list[tuple[str, str]]] = defaultdict(list)
    for r in _select(source, Q_TERM_FORMS):
        forms[r["t"]].append((r["f"], r.get("lang", "")))

    targets: dict[str, list[str]] = defaultdict(list)
    for r in _select(source, Q_RENDERING_EDGES):
        targets[r["src"]].append(r["tgt"])

    relations: dict[str, list[tuple[str, str]]] = defaultdict(list)
    for r in _select(source, Q_TERM_RELATIONS):
        relations[r["src"]].append((r["rel"], r["o"]))

    for c, src in concept_terms:
        p = profiles[c]
        for tgt in targets.get(src, ()):
            for form, lang in forms.get(tgt, ()):
                p.renderings[(form, lang)] += 1
        for rel, other in relations.get(src, ()):
            if rel in p.related:
                p.related[rel].extend(forms.get(other, ()))

    for r in _select(source, Q_LEXICON, scope):
        p = profiles.get(r["c"])
        if p is None or not r.get("pl"):
            continue
        entry = f'{r["pl"]} ({r["al"]})' if r.get("al") else r["pl"]
        if entry not in p.lexicon:
            p.lexicon.append(entry)

    for r in _select(source, Q_PAGE_COUNT, scope):
        if r["c"] in profiles:
            profiles[r["c"]].n_pages = int(float(r["n"]))

    for p in profiles.values():
        pref = p.labels["pref"][0] if p.labels["pref"] else None
        if not p.label:
            p.label = pref[0] if pref else _iri_tail(p.iri)
        p.lang = _lang_from_iri(p.iri) or (pref[1] if pref else "")

    for p in profiles.values():
        for group in (*p.labels.values(), *p.related.values()):
            group.sort(key=lambda t: (t[0], t[1]))
        p.lexicon.sort()

    return sorted(profiles.values(), key=lambda p: p.iri)


# ---------------------------------------------------------------------
#  Bibliografski entiteti: delo, prevod dela, publikacija, osoba
# ---------------------------------------------------------------------
# Tip u grafu -> (vrsta entiteta, podvrsta). Prioritet određuje koji tip
# važi kada entitet ima više njih; veći broj = specifičniji.
_TYPE_MAP = {
    "Work": ("Work", "", 1),
    "WorkTranslation": ("WorkTranslation", "", 1),
    "Person": ("Person", "", 1),
    "Publication": ("Publication", "Publication", 1),
    "GAVolume": ("Publication", "GAVolume", 2),
    "Translation": ("Publication", "Translation", 2),
    "ResearchWork": ("Publication", "ResearchWork", 2),
    "Lexicon": ("Publication", "Lexicon", 3),
    "Paper": ("Publication", "Paper", 3),
}

# Svojstvo -> (polje, da li je objekat resurs)
_PRED_MAP = {
    "http://www.w3.org/2000/01/rdf-schema#label": ("label", False),
    "http://purl.org/dc/terms/title": ("title", False),
    "http://purl.org/dc/terms/alternative": ("alt_title", False),
    "http://xmlns.com/foaf/0.1/name": ("name", False),
    "http://purl.org/dc/terms/language": ("language", False),
    "http://purl.org/dc/terms/date": ("date", False),
    "https://beyng.com/kg/ontology#gaNumber": ("ga", False),
    "https://beyng.com/kg/ontology#abbreviation": ("abbr", False),
    "https://beyng.com/kg/ontology#hasAuthor": ("author", True),
    "https://beyng.com/kg/ontology#hasEditor": ("editor", True),
    "https://beyng.com/kg/ontology#translatedBy": ("translator", True),
    "https://beyng.com/kg/ontology#translationOfWork": ("of_work", True),
    "https://beyng.com/kg/ontology#translationOf": ("of_pub", True),
}

_BIBLIO_PROPS = (
    "rdfs:label, dcterms:title, dcterms:alternative, foaf:name, dcterms:language, "
    "dcterms:date, ek:gaNumber, ek:abbreviation, ek:hasAuthor, ek:hasEditor, "
    "ek:translatedBy, ek:translationOfWork, ek:translationOf"
)
# Jedan upit po tipu (umesto jednog sa VALUES nad tipovima i svojstvima):
# rdflib tako ne prolazi kroz svojstva svih čvorova u grafu, npr. 40.000 stranica.
Q_BIBLIO_BY_TYPE = {
    t: (
        f"SELECT ?e ?p ?o WHERE {{ ?e a ek:{t} ; ?p ?o . "
        f"FILTER(?p IN ({_BIBLIO_PROPS})) }}"
    )
    for t in _TYPE_MAP
}


@dataclass
class BiblioProfile:
    iri: str
    kind: str
    subtype: str = ""
    fields: dict[str, list[str]] = field(default_factory=lambda: defaultdict(list))
    refs: dict[str, list[str]] = field(default_factory=lambda: defaultdict(list))
    authored: list[str] = field(default_factory=list)      # za osobu: dela čiji je autor
    translated: list[str] = field(default_factory=list)    # za osobu: prevodi

    @property
    def label(self) -> str:
        for key in ("label", "title", "name"):
            if self.fields.get(key):
                return self.fields[key][0]
        return ""


def extract_biblio_profiles(source: GraphSource, kinds: set[str]) -> list[BiblioProfile]:
    ents: dict[str, BiblioProfile] = {}
    best: dict[str, int] = {}
    ek = "https://beyng.com/kg/ontology#"

    rows = [
        {**r, "t": ek + t}
        for t, query in Q_BIBLIO_BY_TYPE.items()
        for r in _select(source, query)
    ]
    for r in rows:
        kind, subtype, prio = _TYPE_MAP[r["t"].removeprefix(ek)]
        p = ents.get(r["e"])
        if p is None:
            p = ents[r["e"]] = BiblioProfile(r["e"], kind, subtype)
            best[r["e"]] = prio
        elif prio > best[r["e"]]:
            p.kind, p.subtype, best[r["e"]] = kind, subtype, prio

        name, is_ref = _PRED_MAP[r["p"]]
        bucket = p.refs if is_ref else p.fields
        if r["o"] not in bucket[name]:
            bucket[name].append(r["o"])

    labels = {iri: p.label for iri, p in ents.items() if p.label}

    def resolve(iri: str) -> str:
        return labels.get(iri) or _iri_tail(iri)

    # Obrnute veze: u grafu autorstvo i prevod stoje samo na strani dela,
    # pa se osobi dodaju ovde -- da bi pitanje "šta je preveo X" moglo da
    # se podudari sa opisom osobe. Radi se pre zamene IRI-ja oznakama.
    for p in ents.values():
        for key, attr in (("author", "authored"), ("translator", "translated")):
            for target in p.refs.get(key, []):
                owner = ents.get(target)
                if owner is not None and p.label and p.label not in getattr(owner, attr):
                    getattr(owner, attr).append(p.label)
        p.refs = {name: [resolve(v) for v in values] for name, values in p.refs.items()}

    for p in ents.values():
        for group in (*p.fields.values(), *p.refs.values(), p.authored, p.translated):
            group.sort()

    return sorted((p for p in ents.values() if p.kind in kinds and p.label), key=lambda p: p.iri)


# ---------------------------------------------------------------------
#  Ulazna tačka
# ---------------------------------------------------------------------
def extract_entities(source: GraphSource, kinds=ALL_KINDS) -> list[EntityRecord]:
    """Vraća EntityRecord za svaku traženu vrstu entiteta, sa tekstom
    koji treba embedovati. Entiteti bez ikakve oznake se preskaču."""
    kinds = tuple(dict.fromkeys(kinds))
    unknown = [k for k in kinds if k not in ALL_KINDS]
    if unknown:
        raise ValueError(f"nepoznate vrste entiteta {unknown}; dozvoljeno: {list(ALL_KINDS)}")

    records: list[EntityRecord] = []

    if CONCEPT in kinds:
        for p in extract_concept_profiles(source):
            text = concept_text(p)
            if text:
                records.append(
                    EntityRecord(p.iri, CONCEPT, p.label, p.lang, text, {"n_pages": p.n_pages})
                )

    wanted = {k for k in kinds if k in BIBLIO_KINDS}
    if wanted:
        for p in extract_biblio_profiles(source, wanted):
            text = biblio_text(p)
            records.append(
                EntityRecord(
                    p.iri, p.kind, p.label, (p.fields.get("language") or [""])[0], text,
                    {"subtype": p.subtype} if p.subtype else {},
                )
            )

    counts = Counter(r.kind for r in records)
    log.info("izdvojeno %d entiteta: %s", len(records), dict(counts))
    return records