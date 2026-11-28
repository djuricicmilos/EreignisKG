"""Izgradnja RDF grafa (RDFLib) iz outputs/kg/{entities,facts}.json prema ontologiji v0.2.

Izlaz (outputs/rdf/):
  ereignis_kg.ttl          – entiteti i činjenice (ono što se pretražuje i vizuelizuje)
  ereignis_provenance.ttl  – za SVAKI dokaz jedan ek:Assertion čvor (rdf:Statement + PROV-O)
Ontologija ostaje u ontology/ereignis_ontology.ttl; za rad u alatu učitaj oba fajla.

Odluke:
  * URI resursa = https://beyng.com/kg/resource/<id>; jedini izuzetak je ek:WebPage, čiji je URI
    originalni URL stranice (linked-data praksa: resurs JE dokument; GraphRAG dobija direktne linkove).
  * SKOS-XL "dumb-down": uz skosxl:prefLabel/altLabel/hiddenLabel dodaje se i skos:prefLabel/... literal,
    da graf razumeju i alati koji znaju samo osnovni SKOS.
  * ek:expresses (Term -> Concept) se materijalizuje kao obrnuti smer SKOS-XL oznaka.
"""
from __future__ import annotations

import json
import time
from collections import Counter

from rdflib import Graph, Literal, Namespace, URIRef
from rdflib.namespace import DCTERMS, FOAF, OWL, PROV, RDF, RDFS, SKOS, XSD

from . import config

EK = Namespace(config.EK_NS)
RES = Namespace(config.EK_RES)
SKOSXL = Namespace("http://www.w3.org/2008/05/skos-xl#")
PREFIXES = {"ek": EK, "dcterms": DCTERMS, "foaf": FOAF, "skos": SKOS, "skosxl": SKOSXL, "prov": PROV,
            "rdf": RDF, "rdfs": RDFS, "xsd": XSD}
SAFE = set("-_./~:")


def iri_part(local: str) -> str:
    """Zadržava slova svih pisama (ä, ß, grčki), procentno kodira sve ostalo što Turtle ne dozvoljava."""
    out = []
    for ch in local:
        if ch.isalnum() or ch in SAFE:
            out.append(ch)
        else:
            out.extend(f"%{b:02X}" for b in ch.encode("utf-8"))
    return "".join(out)


def curie(c: str) -> URIRef:
    prefix, local = c.split(":", 1)
    return URIRef(str(PREFIXES[prefix]) + local)


class RDFBuilder:
    def __init__(self, in_dir=config.KG_DIR):
        with open(in_dir / "entities.json", encoding="utf-8") as fh:
            self.entities = {e["id"]: e for e in json.load(fh)}
        with open(in_dir / "facts.json", encoding="utf-8") as fh:
            self.facts = json.load(fh)
        self.kg = self._graph()
        self.prov = self._graph()
        self.stats = Counter()

    @staticmethod
    def _graph() -> Graph:
        g = Graph()
        for p, ns in PREFIXES.items():
            g.bind(p, ns)
        g.bind("res", RES)
        return g

    def uri(self, eid: str) -> URIRef:
        e = self.entities.get(eid)
        if e and e["type"] == "WebPage" and e["sources"]:
            return URIRef(e["sources"][0])
        return URIRef(str(RES) + iri_part(eid))

    def obj(self, o):
        if isinstance(o, dict):
            dt = XSD.integer if o.get("datatype") == "xsd:integer" else None
            if dt:
                return Literal(int(o["literal"]), datatype=dt)
            return Literal(o["literal"], lang=o.get("lang") if o.get("lang") else None)
        return self.uri(o)

    # ------------------------------------------------------------------ entiteti
    def add_entities(self):
        g = self.kg
        g.add((EK.HeideggerConcepts, RDF.type, SKOS.ConceptScheme))
        for e in self.entities.values():
            u = self.uri(e["id"])
            g.add((u, RDF.type, EK[e["type"]]))
            self.stats[f"type:{e['type']}"] += 1
            if e["type"] == "Concept":
                g.add((u, RDF.type, SKOS.Concept))
                g.add((u, SKOS.inScheme, EK.HeideggerConcepts))
            elif e["type"] == "Term":
                g.add((u, RDF.type, SKOSXL.Label))
            elif e["type"] == "Person":
                g.add((u, RDF.type, FOAF.Person))
            if e["type"] != "Term":          # Term ima literalForm sa jezičkom oznakom
                g.add((u, RDFS.label, Literal(e["label"])))

    # ------------------------------------------------------------------ činjenice
    def add_facts(self, provenance: bool = True):
        g = self.kg
        term_form = {}
        for f in self.facts:
            if f["predicate"] == "skosxl:literalForm":
                o = f["object"]
                term_form[f["subject"]] = Literal(o["literal"], lang=o.get("lang"))
        dumb = {"skosxl:prefLabel": SKOS.prefLabel, "skosxl:altLabel": SKOS.altLabel,
                "skosxl:hiddenLabel": SKOS.hiddenLabel}
        runs = {}
        for f in self.facts:
            s, p, o = self.uri(f["subject"]), curie(f["predicate"]), self.obj(f["object"])
            g.add((s, p, o))
            self.stats[f"pred:{f['predicate']}"] += 1
            if f["predicate"] in dumb and f["object"] in term_form:
                g.add((s, dumb[f["predicate"]], term_form[f["object"]]))       # SKOS-XL dumb-down
                g.add((o, EK.expresses, s))                                    # Term -> Concept
            if provenance:
                for i, ev in enumerate(f["evidence"]):
                    self.add_assertion(f, i, ev, s, p, o, runs)

    def add_assertion(self, f, i, ev, s, p, o, runs):
        g = self.prov
        a = RES[f"assertion/{f['id']}-{i}"]
        g.add((a, RDF.type, EK.Assertion))
        g.add((a, RDF.subject, s))
        g.add((a, RDF.predicate, p))
        g.add((a, RDF.object, o))
        page = self.page_uri(ev["url"])
        g.add((a, PROV.wasDerivedFrom, page))
        g.add((a, EK.evidenceText, Literal(ev["text"])))
        g.add((a, EK.verification, Literal(ev["verification"])))
        g.add((a, EK.extractionMethod, Literal(ev["method"])))
        family = ev["method"].split(":")[0] + (":" + ev["method"].split(":")[1] if ev["method"].startswith("llm") else "")
        run = runs.get(family)
        if run is None:
            run = RES[f"run/{iri_part(family.replace(':', '-'))}"]
            runs[family] = run
            g.add((run, RDF.type, EK.ExtractionRun))
            g.add((run, RDFS.label, Literal(f"{family} (extractor {config.EXTRACTOR_VERSION})")))
        g.add((a, PROV.wasGeneratedBy, run))
        if i == 0 and f.get("evidence_count", 1) > len(f["evidence"]):
            # dokazi preko limita nisu sačuvani pojedinačno, ali se zna njihov broj
            g.add((a, EK.evidenceCount, Literal(f["evidence_count"], datatype=XSD.integer)))
        self.stats["assertions"] += 1

    @staticmethod
    def page_uri(url: str) -> URIRef:
        return URIRef(url)

    # ------------------------------------------------------------------ izlaz
    def build(self, out_dir=config.OUT_DIR / "rdf", provenance: bool = True) -> dict:
        t0 = time.time()
        self.add_entities()
        self.add_facts(provenance)
        out_dir.mkdir(parents=True, exist_ok=True)
        self.kg.serialize(out_dir / "ereignis_kg.ttl", format="turtle", encoding="utf-8")
        if provenance:
            self.prov.serialize(out_dir / "ereignis_provenance.ttl", format="turtle", encoding="utf-8")
        rep = {"kg_triples": len(self.kg), "provenance_triples": len(self.prov),
               "assertions": self.stats["assertions"], "seconds": round(time.time() - t0, 1),
               "types": {k[5:]: v for k, v in self.stats.items() if k.startswith("type:")}}
        with open(out_dir / "rdf_report.json", "w", encoding="utf-8") as fh:
            json.dump(rep, fh, ensure_ascii=False, indent=1)
        return rep
