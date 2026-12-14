"""Autoritativni podgraf za jedan pojam + dokazi iz grafa porekla.

Ovo je "graph" polovina hibridnog retrievala: ne pogađa se iz teksta,
nego se čita iz grafa. Svaka vraćena činjenica nosi i trojku, da bi se
za nju mogao povući dokaz (ek:Assertion).
"""
from __future__ import annotations

from dataclasses import dataclass, field

from . import config
from .graph import PREFIXES, GraphSource

EK = config.EK_NS


@dataclass
class Fact:
    """Jedna činjenica iz grafa, pripremljena za kontekst."""

    text: str                       # čitljiv oblik za LLM
    kind: str                       # rendering | lexicon | page | biblio | correspondence
    page: str | None = None         # IRI stranice (= URL), ako postoji
    triple: tuple[str, str, str] | None = None   # za traženje dokaza
    evidence: list[dict] = field(default_factory=list)


def _q(source: GraphSource, body: str, **kw) -> list[dict]:
    return source.select(PREFIXES + body.format(**kw))


# ---------------------------------------------------------------------
#  Prevodna rešenja -- najvredniji deo grafa za ovaj projekat
# ---------------------------------------------------------------------
def renderings(source: GraphSource, concept: str) -> list[Fact]:
    rows = _q(
        source,
        """
        SELECT ?src ?srcForm ?tgt ?tgtForm ?kind ?pub ?pubLabel ?tname WHERE {{
          <{c}> skosxl:prefLabel ?src .
          ?r a ek:TermRendering ; ek:sourceTerm ?src ; ek:targetTerm ?tgt .
          ?src skosxl:literalForm ?srcForm .
          ?tgt skosxl:literalForm ?tgtForm .
          OPTIONAL {{ ?r ek:renderingKind ?kind }}
          OPTIONAL {{ ?r ek:inPublication ?pub . OPTIONAL {{ ?pub rdfs:label ?pubLabel }} }}
          OPTIONAL {{ ?r ek:byTranslator ?tr . OPTIONAL {{ ?tr foaf:name ?tname }}
                      OPTIONAL {{ ?tr rdfs:label ?tname }} }}
        }} LIMIT {n}
        """,
        c=concept,
        n=config.MAX_FACTS_PER_CONCEPT,
    )
    out = []
    for r in rows:
        parts = [f'„{r["srcForm"]}" se prevodi kao „{r["tgtForm"]}"']
        if r.get("tname"):
            parts.append(f'prevodilac {r["tname"]}')
        if r.get("pubLabel"):
            parts.append(f'u: {r["pubLabel"]}')
        if r.get("kind"):
            parts.append(f'vrsta: {r["kind"]}')
        out.append(
            Fact(
                text="; ".join(parts),
                kind="rendering",
                triple=(r["src"], f"{EK}renderedAs", r["tgt"]),
            )
        )
    return out


# ---------------------------------------------------------------------
#  Leksikonske odrednice -- različita tumačenja istog pojma
# ---------------------------------------------------------------------
def lexicon_entries(source: GraphSource, concept: str) -> list[Fact]:
    rows = _q(
        source,
        """
        SELECT ?e ?eLabel ?pubLabel ?hwForm ?author WHERE {{
          ?e a ek:LexiconEntry ; ek:describesConcept <{c}> .
          OPTIONAL {{ ?e rdfs:label ?eLabel }}
          OPTIONAL {{ ?e ek:entryOf ?pub . OPTIONAL {{ ?pub rdfs:label ?pubLabel }} }}
          OPTIONAL {{ ?e ek:headword ?hw . ?hw skosxl:literalForm ?hwForm }}
          OPTIONAL {{ ?e ek:hasAuthor ?a . OPTIONAL {{ ?a rdfs:label ?author }} }}
        }} LIMIT {n}
        """,
        c=concept,
        n=config.MAX_FACTS_PER_CONCEPT,
    )
    out = []
    for r in rows:
        parts = ["leksikonska odrednica"]
        if r.get("hwForm"):
            parts.append(f'naslovni izraz „{r["hwForm"]}"')
        if r.get("author"):
            parts.append(f'autor {r["author"]}')
        if r.get("pubLabel"):
            parts.append(f'u: {r["pubLabel"]}')
        out.append(
            Fact(
                text="; ".join(parts),
                kind="lexicon",
                triple=(r["e"], f"{EK}describesConcept", concept),
            )
        )
    return out


# ---------------------------------------------------------------------
#  Stranice koje razmatraju pojam + njihov bibliografski kontekst
# ---------------------------------------------------------------------
def pages_for_concept(source: GraphSource, concept: str) -> list[Fact]:
    rows = _q(
        source,
        """
        SELECT ?p ?pLabel ?pageNo ?pubLabel ?textTitle ?authorName WHERE {{
          ?p ek:discussesConcept <{c}> .
          OPTIONAL {{ ?p rdfs:label ?pLabel }}
          OPTIONAL {{ ?p ek:pageNumber ?pageNo }}
          OPTIONAL {{ ?p ek:pageOf ?pub .
                      OPTIONAL {{ ?pub rdfs:label ?pubLabel }} }}
          OPTIONAL {{ ?p ek:presentsText ?t .
                      OPTIONAL {{ ?t dcterms:title ?textTitle }}
                      OPTIONAL {{ ?t ek:hasAuthor ?a . OPTIONAL {{ ?a rdfs:label ?authorName }} }} }}
        }} LIMIT {n}
        """,
        c=concept,
        n=config.MAX_FACTS_PER_CONCEPT,
    )
    out = []
    for r in rows:
        parts = []
        if r.get("textTitle"):
            parts.append(r["textTitle"])
        if r.get("authorName"):
            parts.append(f'autor {r["authorName"]}')
        if r.get("pubLabel"):
            parts.append(f'u: {r["pubLabel"]}')
        if r.get("pageNo"):
            parts.append(f'str. {r["pageNo"]}')
        out.append(
            Fact(
                text="pojam se razmatra na: " + ("; ".join(parts) or r.get("pLabel", r["p"])),
                kind="page",
                page=r["p"],
                triple=(r["p"], f"{EK}discussesConcept", concept),
            )
        )
    return out


# ---------------------------------------------------------------------
#  Paralelna mesta -- prevodi nemaju istu paginaciju
# ---------------------------------------------------------------------
def correspondences(source: GraphSource, page: str) -> list[Fact]:
    rows = _q(
        source,
        """
        SELECT ?rng ?pubLabel WHERE {{
          ?corr a ek:PageCorrespondence ; ek:fromPage <{p}> ; ek:toPageRange ?rng .
          OPTIONAL {{ ?corr ek:toPublication ?pub . OPTIONAL {{ ?pub rdfs:label ?pubLabel }} }}
        }} LIMIT 5
        """,
        p=page,
    )
    return [
        Fact(
            text=f'paralelno mesto: str. {r["rng"]}'
            + (f' u: {r["pubLabel"]}' if r.get("pubLabel") else ""),
            kind="correspondence",
            page=page,
        )
        for r in rows
    ]


# ---------------------------------------------------------------------
#  Dokazi iz grafa porekla
# ---------------------------------------------------------------------
def attach_evidence(source: GraphSource, facts: list[Fact]) -> list[Fact]:
    """Za svaku činjenicu traži ek:Assertion čvorove i uz nju veže
    doslovni citat, izvornu stranicu i status verifikacije.

    Ako graf porekla nije dostupan (lokalni rdflib bez učitanog
    ereignis_provenance.ttl), činjenice ostaju bez citata.
    """
    if not source.has_provenance:
        return facts

    for f in facts:
        if not f.triple:
            continue
        s, p, o = f.triple
        rows = source.select(
            PREFIXES
            + f"""
            SELECT ?citat ?page ?ver ?method WHERE {{
              ?a a ek:Assertion ;
                 rdf:subject <{s}> ; rdf:predicate <{p}> ; rdf:object <{o}> ;
                 ek:evidenceText ?citat ;
                 prov:wasDerivedFrom ?page .
              OPTIONAL {{ ?a ek:verification ?ver }}
              OPTIONAL {{ ?a ek:extractionMethod ?method }}
            }} LIMIT {config.MAX_EVIDENCE_PER_FACT}
            """,
            prov=True,
        )
        f.evidence = rows
        if rows and not f.page:
            f.page = rows[0]["page"]
    return facts


def subgraph_for_concept(source: GraphSource, concept: str, with_evidence: bool = True) -> list[Fact]:
    facts = renderings(source, concept)
    facts += lexicon_entries(source, concept)
    facts += pages_for_concept(source, concept)
    if with_evidence:
        facts = attach_evidence(source, facts)
    return facts
