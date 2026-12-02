"""Izgradnja RDF grafa u Turtle formatu i provera grafa SPARQL upitima.

    python build_rdf.py                  # outputs/kg -> outputs/rdf/*.ttl  + provere
    python build_rdf.py --no-provenance  # samo ereignis_kg.ttl (brže, manji fajl)
    python build_rdf.py --check          # samo provere nad već napravljenim .ttl fajlovima
    python build_rdf.py --query queries/01_prevodi_ereignis.rq
"""
import argparse
import json
import sys
import time
from pathlib import Path

from rdflib import Graph

from ekg import config
from ekg.rdf_build import RDFBuilder


if hasattr(sys.stdout, "reconfigure"):
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")

RDF_DIR = config.OUT_DIR / "rdf"
PFX = """PREFIX ek: <https://beyng.com/kg/ontology#>
PREFIX skos: <http://www.w3.org/2004/02/skos/core#>
PREFIX skosxl: <http://www.w3.org/2008/05/skos-xl#>
PREFIX prov: <http://www.w3.org/ns/prov#>
PREFIX rdf: <http://www.w3.org/1999/02/22-rdf-syntax-ns#>
"""

# Svaka provera vraća PREKRŠAJE; očekivano je 0.
CHECKS = {
    "Term mora imati tačno jedan skosxl:literalForm (SKOS-XL)":
        "SELECT ?t (COUNT(?f) AS ?n) WHERE { ?t a ek:Term . OPTIONAL { ?t skosxl:literalForm ?f } } "
        "GROUP BY ?t HAVING (COUNT(?f) != 1)",
    "Pojam ima najviše jedan skos:prefLabel po jeziku (SKOS S14)":
        "SELECT ?c ?lg (COUNT(?l) AS ?n) WHERE { ?c a ek:Concept ; skos:prefLabel ?l . BIND(lang(?l) AS ?lg) } "
        "GROUP BY ?c ?lg HAVING (COUNT(?l) > 1)",
    "prefLabel, altLabel i hiddenLabel su disjunktni (SKOS S13)":
        "SELECT ?c ?t WHERE { ?c skosxl:prefLabel ?t . { ?c skosxl:altLabel ?t } UNION { ?c skosxl:hiddenLabel ?t } }",
    "Svaki pojam ima prefLabel i pripada šemi":
        "SELECT ?c WHERE { ?c a ek:Concept . FILTER NOT EXISTS { ?c skosxl:prefLabel ?x } }",
    "Izraz nije istovremeno i pojam (SKOS-XL disjunktnost)":
        "SELECT ?x WHERE { ?x a ek:Term , skos:Concept }",
    "Prevodno rešenje ima izvorni i ciljni izraz":
        "SELECT ?r WHERE { ?r a ek:TermRendering . "
        "FILTER (NOT EXISTS { ?r ek:sourceTerm ?s } || NOT EXISTS { ?r ek:targetTerm ?t }) }",
}
PROV_CHECKS = {
    "Svaka tvrdnja ima izvornu stranicu i citat (PROV-O)":
        "SELECT ?a WHERE { ?a a ek:Assertion . "
        "FILTER (NOT EXISTS { ?a prov:wasDerivedFrom ?p } || NOT EXISTS { ?a ek:evidenceText ?e }) }",
}


def load(paths):
    g = Graph()
    for p in paths:
        t0 = time.time()
        g.parse(p, format="turtle")
        print(f"  učitano {p.name}: {len(g):,} trojki ukupno ({time.time() - t0:.0f} s)")
    return g


def run_checks(with_prov: bool):
    kg_path, prov_path = RDF_DIR / "ereignis_kg.ttl", RDF_DIR / "ereignis_provenance.ttl"
    g = load([kg_path])
    results = {}
    for name, q in CHECKS.items():
        results[name] = len(list(g.query(PFX + q)))
    if with_prov and prov_path.exists():
        pg = load([prov_path])
        for name, q in PROV_CHECKS.items():
            results[name] = len(list(pg.query(PFX + q)))
        # pokrivenost: svaka trojka iz kg grafa ima bar jednu tvrdnju (osim tipova/oznaka koje dodaje builder)
        results["Trojke bez tvrdnje o poreklu"] = coverage(g, pg)
    print("\nPROVERE (broj prekršaja, očekivano 0):")
    for k, v in results.items():
        print(f"  [{'OK ' if v == 0 else 'GREŠKA'}] {k}: {v}")
    return results


def coverage(g, pg) -> int:
    from rdflib.namespace import RDF, RDFS, SKOS
    from ekg.rdf_build import EK
    stated = set()
    for a in pg.subjects(RDF.type, EK.Assertion):
        stated.add((pg.value(a, RDF.subject), pg.value(a, RDF.predicate), pg.value(a, RDF.object)))
    derived = {RDF.type, RDFS.label, SKOS.prefLabel, SKOS.altLabel, SKOS.hiddenLabel, SKOS.inScheme, EK.expresses}
    return sum(1 for t in g if t[1] not in derived and t not in stated)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--no-provenance", action="store_true")
    ap.add_argument("--check", action="store_true", help="samo provere")
    ap.add_argument("--query", type=Path, help="pokreni SPARQL upit iz fajla")
    args = ap.parse_args()
    if args.query:
        files = [RDF_DIR / "ereignis_kg.ttl"]
        if "prov:" in args.query.read_text(encoding="utf-8") and (RDF_DIR / "ereignis_provenance.ttl").exists():
            files.append(RDF_DIR / "ereignis_provenance.ttl")
        g = load(files)
        res = g.query(args.query.read_text(encoding="utf-8"))
        for row in res:
            print(" | ".join("" if v is None else str(v) for v in row))
        return
    if not args.check:
        print("Gradim RDF graf ...")
        rep = RDFBuilder().build(RDF_DIR, provenance=not args.no_provenance)
        print(json.dumps(rep, ensure_ascii=False, indent=1))
    run_checks(with_prov=not args.no_provenance)


if __name__ == "__main__":
    main()
