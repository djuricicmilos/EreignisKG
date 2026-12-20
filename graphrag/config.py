"""Podešavanja GraphRAG sloja.

Ulazi (svi su izlazi postojećeg pipeline-a, ništa se ne gradi ovde):

  outputs/rdf/ereignis_kg.ttl          glavni graf, ~702.000 trojki
  outputs/rdf/ereignis_provenance.ttl  dokazi, ~5.180.000 trojki
  data/all/pages.jsonl                 tekst stranica -- NIJE u grafu

Graf porekla je prevelik za rdflib u memoriji. Ako je postavljen
EKG_SPARQL, oba grafa se čitaju preko endpointa (Fuseki/GraphDB);
u suprotnom se lokalno učitava samo glavni graf, a dokazi se
preskaču uz upozorenje.
"""
import os
from pathlib import Path

_PARENT = Path(__file__).resolve().parent.parent
# graphrag/ je u repozitorijumu pored knowledge_graph/, a izlazi pipeline-a
# (outputs/, data/) su unutar knowledge_graph/. Ako je graphrag/ premešten
# unutar knowledge_graph/, roditelj je već tačan koren.
ROOT = _PARENT / "knowledge_graph" if (_PARENT / "knowledge_graph").is_dir() else _PARENT

RDF_DIR = ROOT / "outputs" / "rdf"
KG_TTL = Path(os.getenv("EKG_KG_TTL", RDF_DIR / "ereignis_kg.ttl"))
PROV_TTL = Path(os.getenv("EKG_PROV_TTL", RDF_DIR / "ereignis_provenance.ttl"))
PAGES_JSONL = Path(os.getenv("EKG_DATA", ROOT / "data" / "all" / "pages.jsonl"))

OUT_DIR = ROOT / "outputs" / "graphrag"
INDEX_DIR = OUT_DIR / "index"

# SPARQL endpoint za upite (preporučeno zbog grafa porekla).
#   http://localhost:3030/ereignis/query
SPARQL_ENDPOINT = os.getenv("EKG_SPARQL") or None

EK_NS = "https://beyng.com/kg/ontology#"
EK_RES = "https://beyng.com/kg/resource/"

# Isti izvorni jezici kao u ekg/deterministic.py:793 -- pojam postoji
# samo za izraz na izvornom jeziku.
CONCEPT_LANGS = ("de", "grc", "la")

# Segmentacija teksta za vektorski indeks.
PASSAGE_CHARS = 1200
PASSAGE_OVERLAP = 200

# Retrieval.
TOP_K_CONCEPTS = 3        # koliko pojmova iz pitanja se prati u graf
TOP_K_PASSAGES = 8        # koliko pasusa ulazi u kontekst
MAX_FACTS_PER_CONCEPT = 12
MAX_EVIDENCE_PER_FACT = 2

# LLM (isti podrazumevani model kao ekg/config.py).
LLM_MODEL = os.getenv("EKG_MODEL", "claude-sonnet-5-5")
LLM_MAX_TOKENS = 2048

# ---------------------------------------------------------------------
#  Semantički retrieval entiteta (graphrag/entities)
# ---------------------------------------------------------------------
def _opt_float(name: str) -> float | None:
    raw = os.getenv(name)
    return float(raw) if raw not in (None, "") else None


# Qdrant: server (EKG_QDRANT_URL) ili lokalni režim na disku bez servera.
# Lokalni režim je namenjen malim kolekcijama (~20.000 tačaka) -- ovaj graf
# ima ~15.400 pojmova i ~2.000 bibliografskih entiteta, pa staje, ali za
# veće kolekcije ili više procesa koristi server:
#   docker run -p 6333:6333 -v qdrant_data:/qdrant/storage qdrant/qdrant
QDRANT_URL = os.getenv("EKG_QDRANT_URL") or None
QDRANT_API_KEY = os.getenv("EKG_QDRANT_API_KEY") or None
QDRANT_PATH = Path(os.getenv("EKG_QDRANT_PATH", OUT_DIR / "qdrant"))
ENTITY_COLLECTION = os.getenv("EKG_ENTITY_COLLECTION", "ereignis_entities")

# Embeder (vidi entities/embedders.py za preset-e). "hashing" ne traži
# model ni mrežu, ali je leksički; za semantiku koristi "e5" ili "bge-m3".
ENTITY_EMBEDDER = os.getenv("EKG_ENTITY_EMBEDDER", "e5")

# Koje vrste entiteta ulaze u indeks. Term, TermRendering i WebPage su
# namerno izostavljeni (vidi entities/README.md).
ENTITY_KINDS = tuple(
    k.strip()
    for k in os.getenv(
        "EKG_ENTITY_KINDS", "Concept,Work,WorkTranslation,Publication,Person"
    ).split(",")
    if k.strip()
)

# Odsecanje slabih pogodaka pri povezivanju pitanja sa pojmovima. Kosinusne
# sličnosti zavise od modela (e5 daje uska, visoka opsega), zato nema
# podrazumevane vrednosti -- odredi je uz `entities eval`.
#   MIN_SCORE: apsolutni prag;  MARGIN: zadrži pogotke do X ispod najboljeg.
ENTITY_MIN_SCORE = _opt_float("EKG_ENTITY_MIN_SCORE")
ENTITY_SCORE_MARGIN = _opt_float("EKG_ENTITY_MARGIN")
if ENTITY_MIN_SCORE is None:
    ENTITY_MIN_SCORE = 0.82
# Hibridni linker: "fallback" = semantika samo kada leksikon ništa ne nađe;
# "always" = semantički pogoci se dodaju uvek (traži kalibrisan prag).
ENTITY_HYBRID_MODE = os.getenv("EKG_ENTITY_HYBRID", "fallback")
# U režimu "always": koliko mesta od TOP_K_CONCEPTS je rezervisano za semantiku.
ENTITY_SEMANTIC_RESERVE = int(os.getenv("EKG_ENTITY_SEMANTIC_RESERVE", "1"))

# ---------------------------------------------------------------------
#  Obilazak grafa od pronađenih entiteta (graphrag/entities/traversal.py)
# ---------------------------------------------------------------------
# Dubina: 0 = samo činjenice o samom pogođenom entitetu; 1 = i o njegovim
# susedima (razlikovani pojmovi, originalno delo, prevodilac, ...).
TRAVERSAL_DEPTH = int(os.getenv("EKG_TRAVERSAL_DEPTH", "1"))
# Ukupan broj činjenica u kontekstu, po pogođenom entitetu, po susedu.
TRAVERSAL_MAX_FACTS = int(os.getenv("EKG_TRAVERSAL_MAX_FACTS", "40"))
TRAVERSAL_PER_ENTITY = int(os.getenv("EKG_TRAVERSAL_PER_ENTITY", "12"))
TRAVERSAL_PER_NEIGHBOR = int(os.getenv("EKG_TRAVERSAL_PER_NEIGHBOR", "3"))

OXIGRAPH_PATH = Path(__file__).resolve().parent / "local_search" / "storage" / "oxigraph"