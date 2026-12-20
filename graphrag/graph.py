"""Čitanje grafa: izvor podataka, povezivanje pitanja sa pojmovima,
povlačenje činjenica i dokaza.

Sve je usklađeno sa ontologijom v0.3.0 i sa onim što `ekg/rdf_build.py`
zaista upisuje:

  * pojam je ek:Concept, a oznake postoje i u SKOS-XL obliku
    (skosxl:prefLabel -> ek:Term -> skosxl:literalForm) i kao obične
    SKOS literale (dumb-down, rdf_build.py:264-274). Za povezivanje
    pitanja koristimo literale -- jedan hop.
  * ek:discussesConcept i ek:mentionsTerm imaju domen ek:WebPage.
  * IRI stranice JE njen URL, procentno kodiran (rdf_build.page_uri).
  * dokazi su u zasebnom grafu kao reifikovani ek:Assertion čvorovi.
"""
from __future__ import annotations

import sys
import unicodedata
from dataclasses import dataclass, field
from urllib.parse import quote
import re

from . import config

PREFIXES = """
PREFIX ek:      <https://beyng.com/kg/ontology#>
PREFIX res:     <https://beyng.com/kg/resource/>
PREFIX rdf:     <http://www.w3.org/1999/02/22-rdf-syntax-ns#>
PREFIX rdfs:    <http://www.w3.org/2000/01/rdf-schema#>
PREFIX skos:    <http://www.w3.org/2004/02/skos/core#>
PREFIX skosxl:  <http://www.w3.org/2008/05/skos-xl#>
PREFIX dcterms: <http://purl.org/dc/terms/>
PREFIX foaf:    <http://xmlns.com/foaf/0.1/>
PREFIX prov:    <http://www.w3.org/ns/prov#>
"""


def page_iri(url: str) -> str:
    """Isto kodiranje kao ekg/rdf_build.py:page_uri -- da bi pasus iz
    pages.jsonl mogao da se spoji sa čvorom stranice u grafu."""
    return quote(url, safe=":/?#[]@!$&'()*+,;=%")


def fold(s: str) -> str:
    """Ključ za poređenje izraza iz pitanja sa oznakama iz grafa.

    Uklanja akcente (bitno za starogrčki) i razliku malih/velikih slova.
    PAŽNJA: time se gubi razlika Sein/sein, koju pipeline svesno čuva
    (ekg/postprocess.py). Zato `ConceptLinker` prvo traži tačno
    poklapanje, a presavijeni ključ koristi samo kao rezervu.
    """
    s = unicodedata.normalize("NFD", s.strip())
    s = "".join(c for c in s if not unicodedata.combining(c))
    return unicodedata.normalize("NFC", s).casefold()


# ---------------------------------------------------------------------
#  Izvor podataka
# ---------------------------------------------------------------------
class GraphSource:
    """Zajednički interfejs: `select` vraća listu dict-ova
    {ime_promenljive: vrednost kao str}."""

    def select(self, query: str, prov: bool = False) -> list[dict]:
        raise NotImplementedError

    @property
    def has_provenance(self) -> bool:
        raise NotImplementedError


class FusekiSource(GraphSource):
    """SPARQL preko HTTP-a. Preporučeno: oba grafa u istom dataset-u,
    pa se dokazi dobijaju bez učitavanja 5,18M trojki u memoriju."""

    def __init__(self, endpoint: str):
        from SPARQLWrapper import JSON, SPARQLWrapper

        self.sw = SPARQLWrapper(endpoint)
        self.sw.setReturnFormat(JSON)
        self.endpoint = endpoint

    @property
    def has_provenance(self) -> bool:
        return True

    def select(self, query: str, prov: bool = False) -> list[dict]:
        self.sw.setQuery(query)
        res = self.sw.query().convert()
        return [
            {k: v["value"] for k, v in row.items()}
            for row in res["results"]["bindings"]
        ]


class LocalSource(GraphSource):
    """rdflib nad .ttl fajlovima. Glavni graf (~702k) je izvodljiv;
    graf porekla se učitava samo ako se eksplicitno zatraži."""

    def __init__(self, kg_path=None, prov_path=None, load_prov: bool = False):
        from rdflib import Graph

        self.kg = Graph()
        path = kg_path or config.KG_TTL
        if not path.exists():
            raise FileNotFoundError(
                f"Nema glavnog grafa: {path}\n"
                "Pokreni `python build_rdf.py` ili uzmi outputs/rdf/ od tima."
            )
        print(f"[graf] učitavam {path.name} ...", file=sys.stderr)
        self.kg.parse(path, format="turtle")
        print(f"[graf] {len(self.kg):,} trojki", file=sys.stderr)

        self.prov = None
        prov_path = prov_path or config.PROV_TTL
        if load_prov and prov_path.exists():
            from rdflib import Graph as G

            print(
                f"[graf] učitavam {prov_path.name} -- 5,18M trojki, "
                "ovo traje i troši mnogo memorije",
                file=sys.stderr,
            )
            self.prov = G()
            self.prov.parse(prov_path, format="turtle")

    @classmethod
    def from_graphs(cls, kg, prov=None) -> "LocalSource":
        """Za testove i za rad nad već učitanim rdflib grafom."""
        obj = cls.__new__(cls)
        obj.kg = kg
        obj.prov = prov
        return obj

    @property
    def has_provenance(self) -> bool:
        return self.prov is not None

    def select(self, query: str, prov: bool = False) -> list[dict]:
        g = self.prov if prov else self.kg
        if g is None:
            return []
        rows = []
        for row in g.query(query):
            rows.append(
                {str(v): str(row[v]) for v in row.labels if row[v] is not None}
            )
        return rows


def open_source(load_prov: bool = False) -> GraphSource:
    """Endpoint ako je postavljen EKG_SPARQL, inače lokalni fajlovi."""
    if config.SPARQL_ENDPOINT:
        return FusekiSource(config.SPARQL_ENDPOINT)
    return LocalSource(load_prov=load_prov)


# ---------------------------------------------------------------------
#  Povezivanje pitanja sa pojmovima (entity linking)
# ---------------------------------------------------------------------
@dataclass
class ConceptHit:
    iri: str
    label: str
    lang: str
    matched: str
    exact: bool
    score: float = 1.0
    via: str = "lexical"


class ConceptLinker:
    """Leksikon svih oznaka pojmova se povlači jednim upitom
    (15.382 pojma) i drži u memoriji."""

    def __init__(self, source: GraphSource):
        self.source = source
        self.by_exact: dict[str, list[tuple[str, str, str]]] = {}
        self.by_fold: dict[str, list[tuple[str, str, str]]] = {}
        self._load()

    def _load(self):
        rows = self.source.select(
            PREFIXES
            + """
            SELECT ?c ?l WHERE {
              ?c a ek:Concept .
              { ?c skos:prefLabel ?l } UNION
              { ?c skos:altLabel ?l }  UNION
              { ?c skos:hiddenLabel ?l }
            }"""
        )
        for r in rows:
            iri, label = r["c"], r["l"]
            # Jezik pojma je u IRI-ju: .../resource/concept/<lang>/<slug>
            lang = iri.rsplit("concept/", 1)[-1].split("/")[0] if "concept/" in iri else ""
            self.by_exact.setdefault(label, []).append((iri, label, lang))
            self.by_fold.setdefault(fold(label), []).append((iri, label, lang))
        print(f"[linker] {len(self.by_exact):,} oznaka pojmova", file=sys.stderr)

    @staticmethod
    def _spans(label: str, hay: str) -> list[tuple[int, int]]:
        """Mesta gde se `label` pojavljuje kao cela reč (ili niz reči)."""
        pat = re.compile(r"(?<!\w)" + re.escape(label) + r"(?!\w)")
        return [m.span() for m in pat.finditer(hay)]

    def link(self, question: str, limit: int = None) -> list[ConceptHit]:
        """Traži najduže oznake koje se pojavljuju u pitanju kao cele reči.

        Duže poklapanje pobeđuje ("Wahrheit des Seyns" pre "Seyn"): oznaka
        čije je svako pojavljivanje deo dužeg poklapanja se odbacuje.
        Tačno poklapanje ide pre presavijenog.
        """
        limit = limit or config.TOP_K_CONCEPTS
        q_exact, q_fold = question, fold(question)
        hits: list[ConceptHit] = []
        seen: set[str] = set()

        for exact in (True, False):
            table = self.by_exact if exact else self.by_fold
            hay = q_exact if exact else q_fold
            candidates = [lbl for lbl in table if len(lbl) > 2 and lbl in hay]
            taken: list[tuple[int, int]] = []        # već pokrivena mesta u pitanju
            for lbl in sorted(candidates, key=lambda l: (-len(l), l)):
                spans = [
                    sp for sp in self._spans(lbl, hay)
                    if not any(a <= sp[0] and sp[1] <= b for a, b in taken)
                ]
                if not spans:
                    continue                         # nije cela reč, ili je deo dužeg poklapanja
                taken.extend(spans)
                for iri, label, lang in table[lbl]:
                    if iri not in seen:
                        seen.add(iri)
                        hits.append(ConceptHit(iri, label, lang, lbl, exact))
                if len(hits) >= limit:
                    return hits[:limit]
        return hits[:limit]
