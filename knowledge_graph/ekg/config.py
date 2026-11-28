"""Centralna podešavanja projekta EKG-Exp1 (putanje, verzije, model)."""
import os
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
DATA_PATH = Path(os.getenv("EKG_DATA", ROOT / "data" / "worker_0" / "pages.jsonl"))
OUT_DIR = ROOT / "outputs"
ONTOLOGY_PATH = ROOT / "ontology" / "ereignis_ontology.ttl"

DET_DIR = OUT_DIR / "deterministic"
LLM_DIR = OUT_DIR / "llm"
LLM_CACHE_DIR = LLM_DIR / "cache"
KG_DIR = OUT_DIR / "kg"

EK_NS = "https://beyng.com/kg/ontology#"
EK_RES = "https://beyng.com/kg/resource/"

EXTRACTOR_VERSION = "0.2.0"

# --- Claude API ---------------------------------------------------------
# Podrazumevano Sonnet 5.5 (bolji kvalitet za suptilne filozofske termine);
# za jeftinije probe: set EKG_MODEL=claude-haiku-5-5
LLM_MODEL = os.getenv("EKG_MODEL", "claude-sonnet-5-5")
PROMPT_VERSION = "p1"
LLM_MAX_TOKENS = 4096
CHUNK_CHARS = 8000          # veličina dela teksta koji se šalje u jednom zahtevu
CHUNK_OVERLAP = 400         # preklapanje da se ne preseče rečenica sa terminom
MAX_EVIDENCE_PER_FACT = 5   # samo za metode ispod; ukupan broj dokaza se uvek čuva u evidence_count
CAPPED_METHODS = ("det:url", "det:signature")

# Cene (USD / 1M tokena), platform.claude.com/docs/en/about-claude/pricing, nov. 2026
PRICES = {
    "claude-haiku-5-5":  {"in": 0.10, "out": 0.50, "batch_in": 0.05, "batch_out": 0.25},
    "claude-sonnet-5-5": {"in": 2.00, "out": 10.0, "batch_in": 1.00, "batch_out": 5.00},
    "claude-opus-5-5":   {"in": 4.00, "out": 20.0, "batch_in": 2.00, "batch_out": 10.0},
}
