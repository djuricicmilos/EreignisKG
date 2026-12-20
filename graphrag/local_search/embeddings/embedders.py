"""Embederi za semantički retrieval entiteta.

Svaki embeder ima `spec` -- rečnik koji ga u potpunosti opisuje (model,
prefiksi, dimenzije). Spec se upisuje uz Qdrant kolekciju pri indeksiranju;
pri pretrazi se embeder pravi iz upisanog speca, tako da upit ne može da
se embeduje drugim modelom od onog kojim je indeks izgrađen (najčešća
tiha greška kod vektorskih indeksa: rezultati su šum, a ništa ne puca).

Upit i dokument se embeduju različito (`embed_query` / `embed_documents`):
e5 modeli su trenirani sa prefiksima "query: " i "passage: " i bez njih
daju primetno lošije rezultate.
"""
from __future__ import annotations

import json
import logging
import os
from typing import Protocol, Sequence

import numpy as np

log = logging.getLogger(__name__)


class Embedder(Protocol):
    spec: dict
    dim: int

    def embed_documents(self, texts: Sequence[str], batch_size: int = 64) -> np.ndarray: ...
    def embed_query(self, text: str) -> np.ndarray: ...


def fingerprint(spec: dict) -> str:
    return json.dumps(spec, sort_keys=True, ensure_ascii=False)


# ---------------------------------------------------------------------
#  Leksički embeder -- bez modela i bez mreže
# ---------------------------------------------------------------------
class HashingEmbedder:
    """Heširani karakter n-grami (scikit-learn). NIJE semantički: pogađa
    samo ono što deli slova sa upitom. Koristi se za testove, za rad bez
    preuzimanja modela i kao polazna linija pri poređenju sa pravim
    modelom."""

    def __init__(self, n_features: int = 2048, ngram_range=(3, 5)):
        from sklearn.feature_extraction.text import HashingVectorizer

        self.dim = int(n_features)
        self.ngram_range = tuple(ngram_range)
        self._vec = HashingVectorizer(
            n_features=self.dim,
            analyzer="char_wb",
            ngram_range=self.ngram_range,
            alternate_sign=False,
            norm="l2",
            lowercase=True,
            strip_accents=None,        # grčki akcenti i umlauti ostaju
        )

    @property
    def spec(self) -> dict:
        return {
            "backend": "hashing",
            "n_features": self.dim,
            "ngram_range": list(self.ngram_range),
        }

    def _encode(self, texts: Sequence[str]) -> np.ndarray:
        if not len(texts):
            return np.zeros((0, self.dim), dtype=np.float32)
        return self._vec.transform(list(texts)).toarray().astype(np.float32)

    def embed_documents(self, texts, batch_size: int = 64) -> np.ndarray:
        return self._encode(texts)

    def embed_query(self, text: str) -> np.ndarray:
        return self._encode([text])[0]


# ---------------------------------------------------------------------
#  Semantički, višejezični embeder
# ---------------------------------------------------------------------
class SentenceTransformerEmbedder:
    def __init__(
        self,
        model: str,
        query_prefix: str = "",
        document_prefix: str = "",
        max_seq_length: int = 512,
        device: str | None = None,
        _model=None,                      # za testove
    ):
        self.model_name = model
        self.query_prefix = query_prefix
        self.document_prefix = document_prefix
        self.max_seq_length = int(max_seq_length)
        self.device = device or os.getenv("EKG_ENTITY_DEVICE") or None
        self._model = _model

    @property
    def spec(self) -> dict:
        return {
            "backend": "sentence-transformers",
            "model": self.model_name,
            "query_prefix": self.query_prefix,
            "document_prefix": self.document_prefix,
            "max_seq_length": self.max_seq_length,
        }

    def _load(self):
        if self._model is None:
            try:
                from sentence_transformers import SentenceTransformer
            except ImportError as e:
                raise RuntimeError(
                    "Za semantičke embedinge treba `pip install sentence-transformers`. "
                    "Bez modela koristi `--embedder hashing` (leksički)."
                ) from e
            log.info("učitavam model %s", self.model_name)
            self._model = SentenceTransformer(self.model_name, device=self.device)
            current = getattr(self._model, "max_seq_length", None) or self.max_seq_length
            self._model.max_seq_length = min(current, self.max_seq_length)
        return self._model

    @property
    def dim(self) -> int:
        return int(self._load().get_sentence_embedding_dimension())

    def _encode(self, texts: Sequence[str], prefix: str, batch_size: int, progress: bool):
        vectors = self._load().encode(
            [prefix + t for t in texts],
            batch_size=batch_size,
            convert_to_numpy=True,
            normalize_embeddings=True,
            show_progress_bar=progress,
        )
        return np.asarray(vectors, dtype=np.float32)

    def embed_documents(self, texts, batch_size: int = 32) -> np.ndarray:
        if not len(texts):
            return np.zeros((0, self.dim), dtype=np.float32)
        return self._encode(texts, self.document_prefix, batch_size, progress=len(texts) > 256)

    def embed_query(self, text: str) -> np.ndarray:
        return self._encode([text], self.query_prefix, 1, progress=False)[0]


# ---------------------------------------------------------------------
#  Preset-i i fabrika
# ---------------------------------------------------------------------
# Kvalitet na starogrčkom i latinskom nije proveren ni za jedan od njih --
# poredi ih na svom setu pitanja (`entities eval`) pre nego što se odlučiš.
PRESETS: dict[str, dict] = {
    "hashing": {"backend": "hashing"},
    "e5": {
        "backend": "sentence-transformers",
        "model": "intfloat/multilingual-e5-base",
        "query_prefix": "query: ",
        "document_prefix": "passage: ",
    },
    "e5-large": {
        "backend": "sentence-transformers",
        "model": "intfloat/multilingual-e5-large",
        "query_prefix": "query: ",
        "document_prefix": "passage: ",
    },
    "bge-m3": {"backend": "sentence-transformers", "model": "BAAI/bge-m3"},
    "minilm": {
        "backend": "sentence-transformers",
        "model": "sentence-transformers/paraphrase-multilingual-MiniLM-L12-v2",
        "max_seq_length": 128,
    },
}


def embedder_from_spec(spec: dict) -> Embedder:
    spec = dict(spec)
    backend = spec.pop("backend", None)
    if backend == "hashing":
        return HashingEmbedder(**spec)
    if backend == "sentence-transformers":
        return SentenceTransformerEmbedder(**spec)
    raise ValueError(f"nepoznat embeder: {backend!r}")


def create_embedder(name: str) -> Embedder:
    """`name` je preset (vidi PRESETS) ili HuggingFace ID modela bez prefiksa."""
    if name in PRESETS:
        return embedder_from_spec(PRESETS[name])
    if "/" in name:
        return SentenceTransformerEmbedder(name)
    raise ValueError(f"nepoznat embeder {name!r}; preset-i: {sorted(PRESETS)}")