# graphrag/projection.py
# O1: RDF (ereignis_kg.ttl) -> igraph.Graph za Leiden, po tabeli iz sekcije 03.
import itertools, math
from collections import defaultdict
from rdflib import Graph, Namespace, RDF
import igraph as ig

TTL = r"C:\Users\Marija\OneDrive - Republički zavod za statistiku\Desktop\Master\Semantički veb\Projekat 2\EreignisKG_outputs\outputs\rdf\ereignis_kg.ttl"
OUT = r"C:\Users\Marija\OneDrive - Republički zavod za statistiku\Desktop\Master\Semantički veb\Projekat 2\EreignisKG_outputs\outputs\projection.pkl"

EK   = Namespace("https://beyng.com/kg/ontology#")
SKOS = Namespace("http://www.w3.org/2004/02/skos/core#")

# --- parametri (sve tri tvoje odluke su ovde) ---
MIN_COOC = 1        # ivica Concept-Concept tek ako dele >= 1 stranice, pre je bila 2
CAP      = 25       # preskoči hub-stranice sa previše pojmova
USE_PMI  = False    # False = sirov broj stranica (03); True = PPMI normalizacija
TERM_WEIGHTS = {EK.renderedAs: 1.0, EK.distinguishedFrom: 1.0,
                EK.derivedFrom: 1.0, EK.variantOf: 0.2}

def main():
    print("Učitavam TTL...")
    g = Graph().parse(TTL, format="turtle")

    # B2 — čvorovi: svi Concept (+label) i Termovi koji su u BAR JEDNOJ Term-Term vezi
    concepts = {str(c): (str(g.value(c, SKOS.prefLabel)) or "")
                for c in g.subjects(RDF.type, EK.Concept)}
    terms = set()
    for p in TERM_WEIGHTS:
        for s, o in g.subject_objects(p):
            terms.add(str(s)); terms.add(str(o))
    terms -= set(concepts)                      # Concept i Term su disjunktni; za svaki slučaj

    nodes = list(concepts) + list(terms)
    idx   = {iri: i for i, iri in enumerate(nodes)}
    ntype = ["concept" if iri in concepts else "term" for iri in nodes]
    label = [concepts.get(iri, "") for iri in nodes]

    w = defaultdict(float)
    def add_edge(a, b, weight):
        if a in idx and b in idx and a != b:
            i, j = sorted((idx[a], idx[b]))
            w[(i, j)] += weight

    # B4 — most Concept-Term (expresses)
    for t, c in g.subject_objects(EK.expresses):
        add_edge(str(t), str(c), 1.0)

    # B5 — Concept-Concept ko-pojavljivanje (discussesConcept)
    page_concepts = defaultdict(set)
    for pg, c in g.subject_objects(EK.discussesConcept):
        page_concepts[pg].add(str(c))
    N  = len(page_concepts)
    df = defaultdict(int)
    for cs in page_concepts.values():
        for c in cs:
            if c in idx: df[idx[c]] += 1
    cooc = defaultdict(int)
    for cs in page_concepts.values():
        cs = sorted(c for c in cs if c in idx)
        if 2 <= len(cs) <= CAP:
            for a, b in itertools.combinations(cs, 2):
                cooc[(idx[a], idx[b])] += 1
    for (i, j), n in cooc.items():
        if n < MIN_COOC: continue
        weight = max(0.0, math.log((n * N) / (df[i] * df[j]))) if USE_PMI else n
        if weight > 0: w[(i, j)] += weight

    # B5b — mentionsTerm, podignuto na Concept preko expresses (slab signal, samo za povezivanje)
    USE_MENTIONS   = False
    MENTION_WEIGHT = 0.3
    if USE_MENTIONS:
        term2concept = {str(t): str(c) for t, c in g.subject_objects(EK.expresses)}
        page_mc = defaultdict(set)
        for pg, t in g.subject_objects(EK.mentionsTerm):
            c = term2concept.get(str(t))
            if c in idx:
                page_mc[pg].add(c)
        for cs in page_mc.values():
            cs = sorted(cs)
            if 2 <= len(cs) <= CAP:
                for a, b in itertools.combinations(cs, 2):
                    add_edge(a, b, MENTION_WEIGHT)


    # B6 — Term-Term ivice
    for p, weight in TERM_WEIGHTS.items():
        for s, o in g.subject_objects(p):
            add_edge(str(s), str(o), weight)

    # B7 — sklapanje igraph grafa
    G = ig.Graph(n=len(nodes), directed=False)
    G.vs["iri"], G.vs["type"], G.vs["label"] = nodes, ntype, label
    edges = list(w.keys())
    G.add_edges(edges)
    G.es["weight"] = [w[e] for e in edges]

    # FAZA C — provere
    print(f"\nčvorova: {G.vcount():,} (concept {ntype.count('concept'):,} | term {ntype.count('term'):,})")
    print(f"ivica:   {G.ecount():,}")
    print(f"izolovanih: {sum(1 for d in G.degree() if d == 0):,}")
    comp = G.connected_components()
    sizes = sorted(comp.sizes(), reverse=True)
    print(f"komponenti: {len(comp):,} | najveće: {sizes[:5]} | udeo u najvećoj: {sizes[0]/G.vcount():.1%}")

    G.write_pickle(OUT)
    print(f"\nSnimljeno: {OUT}")

if __name__ == "__main__":
    main()