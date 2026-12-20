"""EmbeddingGenerator: pretvara listu entiteta u vektore, grupu po grupu.

Vektori se ne drže svi u memoriji: `generate` vraća grupe jednu po jednu, pa
indeksator svaku odmah upiše u Qdrant. Svaka grupa se proverava pre nego što
se upiše, jer pokvaren vektor (NaN, pogrešna dimenzija) u Qdrantu ne puca,
nego tiho kvari pretragu.

Dva nivoa grupisanja:
  chunk_size  koliko se entiteta obrađuje pre jednog upisa u Qdrant
  batch_size  koliko tekstova model obradi odjednom (zavisi od memorije
              mašine; sentence-transformers unutar grupe sam sortira tekstove
              po dužini, pa je dopuna kraćih tekstova minimalna)
"""
from __future__ import annotations

import logging
import time
from typing import Iterator, Sequence

import numpy as np

from graphrag.local_search.embeddings.embedders import Embedder
from graphrag.local_search.models import EntityRecord

log = logging.getLogger(__name__)


class EmbeddingError(RuntimeError):
    """Embeder je vratio vektore koji ne smeju u indeks."""


class EmbeddingGenerator:
    def __init__(self, embedder: Embedder, batch_size: int = 32, chunk_size: int = 256):
        if batch_size < 1 or chunk_size < 1:
            raise ValueError("batch_size i chunk_size moraju biti pozitivni")
        self.embedder = embedder
        self.batch_size = batch_size
        self.chunk_size = chunk_size

    def generate(
        self, records: Sequence[EntityRecord]
    ) -> Iterator[tuple[Sequence[EntityRecord], np.ndarray]]:
        """Vraća (grupa entiteta, matrica vektora) redom, uz zapis napretka."""
        total = len(records)
        started = time.time()
        for start in range(0, total, self.chunk_size):
            chunk = records[start : start + self.chunk_size]
            vectors = self.embedder.embed_documents(
                [r.text for r in chunk], batch_size=self.batch_size
            )
            self._validate(chunk, vectors)
            done = start + len(chunk)
            elapsed = time.time() - started
            eta = elapsed / done * (total - done)
            log.info("embedovano %d/%d (preostalo ~%.0fs)", done, total, eta)
            yield chunk, vectors

    def generate_all(self, records: Sequence[EntityRecord]) -> np.ndarray:
        """Svi vektori odjednom. Za manje skupove i testove; indeksator
        koristi `generate`."""
        parts = [v for _, v in self.generate(records)]
        return np.vstack(parts) if parts else np.zeros((0, self.embedder.dim), np.float32)

    def _validate(self, chunk: Sequence[EntityRecord], vectors: np.ndarray) -> None:
        expected = (len(chunk), int(self.embedder.dim))
        if vectors.shape != expected:
            raise EmbeddingError(f"oblik vektora {vectors.shape}, očekivano {expected}")
        bad = ~np.isfinite(vectors).all(axis=1)
        if bad.any():
            labels = [chunk[i].label for i in np.flatnonzero(bad)[:5]]
            raise EmbeddingError(f"vektori sa NaN/inf vrednostima, npr. za: {labels}")
        if (np.linalg.norm(vectors, axis=1) == 0).any():
            raise EmbeddingError("nulti vektor; verovatno prazan tekst entiteta")