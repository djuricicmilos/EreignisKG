"""Priprema podataka za interaktivnu vizuelizaciju iz RDF grafa (ereignis_kg.ttl).

Struktura grafa (čvorovi, tipovi, atributi, veze) čita se iz RDF-a, a nazivi veza na srpskom iz
ontologije (rdfs:label@sr). Doslovni citati se uzimaju iz outputs/kg/facts.json – to su isti dokazi kao u
ereignis_provenance.ttl, ali se JSON čita mnogo brže od 1,2 miliona trojki.

Izlaz je kompaktan JSON (gzip + base64) koji se ugrađuje u jedan HTML fajl.
"""
from __future__ import annotations

import base64
import gzip
import json
from collections import Counter, defaultdict

from rdflib import Graph, Literal, URIRef
from rdflib.namespace import RDF, RDFS, SKOS

from . import config
from .rdf_build import EK, RES, SKOSXL, RDFBuilder, curie, iri_part

MAX_EVIDENCE = 3          # citata po vezi u prikazu (svi su i dalje u provenance.ttl)
EVIDENCE_CHARS = 300
AGG_TOP = 25              # izvedene veze publikacija -> pojam (preko stranica), najviše po publikaciji
SKIP_EDGE = {RDF.type, SKOS.inScheme, EK.expresses}
LABEL_ATTR = {RDFS.label}
MANUAL_LABELS = {
    "prefLabel": "glavna oznaka", "altLabel": "alternativna oznaka", "hiddenLabel": "gram. oblik",
    "literalForm": "oblik", "title": "naslov", "language": "jezik", "alternative": "drugi naslov",
    "date": "godina", "name": "ime",
}
TYPE_ORDER = ["Concept", "Term", "TermRendering", "Person", "GAVolume", "Translation", "Publication",
              "ResearchWork", "Paper", "Lexicon", "LexiconEntry", "Work", "WorkTranslation", "WebPage",
              "PageCorrespondence"]


def local(u) -> str:
    s = str(u)
    return s.rsplit("#", 1)[-1] if "#" in s else s.rsplit("/", 1)[-1]


def build_viz_data(rdf_dir=config.OUT_DIR / "rdf", kg_dir=config.KG_DIR) -> dict:
    g = Graph().parse(rdf_dir / "ereignis_kg.ttl", format="turtle")
    onto = Graph().parse(config.ONTOLOGY_PATH, format="turtle")

    # --- nazivi veza na srpskom iz ontologije ------------------------------
    pred_label = {}
    for p, lbl in onto.subject_objects(RDFS.label):
        if isinstance(lbl, Literal) and lbl.language == "sr":
            pred_label[p] = str(lbl)

    # --- čvorovi -------------------------------------------------------------
    ntype = {}
    for s, o in g.subject_objects(RDF.type):
        if str(o).startswith(str(EK)) and o != EK.Assertion:
            ntype[s] = local(o)
    ntype.pop(EK.HeideggerConcepts, None)
    idx = {u: i for i, u in enumerate(ntype)}
    labels, attrs = {}, defaultdict(dict)
    for s, p, o in g:
        if s not in idx or not isinstance(o, Literal):
            continue
        if p in LABEL_ATTR:
            labels[s] = str(o)
            continue
        name = MANUAL_LABELS.get(local(p)) or pred_label.get(p) or local(p)
        val = f"{o}@{o.language}" if o.language else str(o)
        prev = attrs[s].get(name)
        attrs[s][name] = val if prev is None else (prev if val in prev.split(" | ") else f"{prev} | {val}")
    for s, t in ntype.items():
        if t == "Term":   # "Ereignis@de" -> oznaka "Ereignis", jezik ostaje u atributu "oblik"
            labels[s] = attrs[s].get("oblik", labels.get(s, local(s))).rsplit("@", 1)[0]
        elif t == "WebPage":
            labels[s] = labels.get(s, str(s)).replace(" | Ereignis", "")[:90]
        labels.setdefault(s, local(s))

    # --- izvori (stranice) po čvoru -----------------------------------------
    with open(kg_dir / "entities.json", encoding="utf-8") as fh:
        ents = json.load(fh)
    id2uri = {}
    for e in ents:
        id2uri[e["id"]] = RDFBuilder.page_uri(e["sources"][0]) if e["type"] == "WebPage" and e["sources"] \
            else URIRef(str(RES) + iri_part(e["id"]))
    sources = {id2uri[e["id"]]: e["sources"][:5] for e in ents}

    # --- dokazi po vezi --------------------------------------------------------
    with open(kg_dir / "facts.json", encoding="utf-8") as fh:
        facts = json.load(fh)
    ev_map = {}
    for f in facts:
        if isinstance(f["object"], dict):
            continue
        key = (id2uri.get(f["subject"]), curie(f["predicate"]), id2uri.get(f["object"]))
        ev_map[key] = ([[e["url"], e["text"][:EVIDENCE_CHARS], e["method"], e["verification"]]
                        for e in f["evidence"][:MAX_EVIDENCE]], f.get("evidence_count", len(f["evidence"])))

    # --- veze -------------------------------------------------------------------
    preds, pidx, edges = [], {}, []
    stats = Counter()

    def pred_index(key, label):
        if key not in pidx:
            pidx[key] = len(preds)
            preds.append([key, label])
        return pidx[key]

    page_pub, page_concepts = {}, defaultdict(set)
    for s, p, o in g:
        if p in SKIP_EDGE or not isinstance(o, URIRef) or s not in idx or o not in idx:
            continue
        key = local(p)
        label = MANUAL_LABELS.get(key) or pred_label.get(p) or key
        ev, n = ev_map.get((s, p, o), ([], 0))
        edges.append([idx[s], idx[o], pred_index(key, label), ev, n, 0])
        stats[key] += 1
        if p == EK.pageOf:
            page_pub[s] = o
        elif p == EK.discussesConcept and ntype.get(s) == "WebPage":
            page_concepts[s].add(o)

    # --- izvedene veze za pregled: publikacija -> pojam (broj stranica) -------------
    agg = defaultdict(Counter)
    for page, cs in page_concepts.items():
        pub = page_pub.get(page)
        if pub:
            for c in cs:
                agg[pub][c] += 1
    ai = pred_index("razmatraPojamAgg", "razmatra pojam (preko stranica)")
    for pub, cnt in agg.items():
        for c, n in cnt.most_common(AGG_TOP):
            edges.append([idx[pub], idx[c], ai, [], n, 1])
            stats["agg"] += 1

    order = {t: i for i, t in enumerate(TYPE_ORDER)}
    types = sorted(set(ntype.values()), key=lambda t: order.get(t, 99))
    tix = {t: i for i, t in enumerate(types)}
    nodes = [[str(u), tix[ntype[u]], labels[u], attrs.get(u, {}), sources.get(u, [])] for u in ntype]
    data = {"types": types, "preds": preds, "nodes": nodes, "edges": edges,
            "meta": {"nodes": len(nodes), "edges": len(edges), "kg_triples": len(g),
                     "by_type": dict(Counter(ntype.values()))}}
    return data


def encode(data: dict) -> str:
    raw = json.dumps(data, ensure_ascii=False, separators=(",", ":")).encode("utf-8")
    return base64.b64encode(gzip.compress(raw, 9)).decode("ascii")
