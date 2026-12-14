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

ROOT = Path(__file__).resolve().parent.parent          # knowledge_graph/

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
