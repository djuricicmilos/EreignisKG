"""Indexing pipeline: graf -> entiteti -> tekst -> embedding -> Qdrant.

Ponovno pokretanje je jeftino: embeduju se samo entiteti čiji se tekst
promenio (poredi se `text_hash`), a entiteti kojih više nema u grafu se
brišu. Pokreće se posle svakog `build_rdf.py`.
"""
from __future__ import annotations

import logging
import time
from collections import Counter
from dataclasses import dataclass, field
from typing import Iterable, Sequence

from graphrag import config
from graphrag.graph import GraphSource
from graphrag.local_search.embeddings.embedders import Embedder
from graphrag.local_search.embeddings.embedding_generator import EmbeddingGenerator
from graphrag.local_search.entities.entity_extractor import extract_entities
from graphrag.local_search.models import EntityRecord
from graphrag.local_search.storage.vector_store import EntityStore

log = logging.getLogger(__name__)

@dataclass
class IndexReport:
    total: int = 0              # entiteta u grafu za tražene vrste
    embedded: int = 0           # novih ili izmenjenih
    unchanged: int = 0
    deleted: int = 0
    seconds: float = 0.0
    by_kind: dict = field(default_factory=dict)

    def __str__(self) -> str:
        return (
            f"{self.total} entiteta ({self.by_kind}); embedovano {self.embedded}, "
            f"nepromenjeno {self.unchanged}, obrisano {self.deleted}, {self.seconds:.1f}s"
        )


def build_index(
    source: GraphSource | None,
    store: EntityStore,
    embedder: Embedder,
    kinds: Iterable[str] | None = None,
    recreate: bool = False,
    batch_size: int = 32,
    records: Sequence[EntityRecord] | None = None,
) -> IndexReport:
    """`records` se zadaje samo kada su entiteti već izdvojeni (testovi)."""
    t0 = time.time()
    kinds = tuple(dict.fromkeys(kinds or config.ENTITY_KINDS))
    if records is None:
        if source is None:
            raise ValueError("potreban je ili `source` ili `records`")
        records = extract_entities(source, kinds)

    store.ensure_collection(embedder, recreate=recreate)
    existing = store.existing(kinds)

    # Zaštita: prazan rezultat iz grafa (pogrešna putanja, prazan endpoint)
    # ne sme tiho da obriše postojeći indeks.
    if not records and existing and not recreate:
        raise RuntimeError(
            f"Graf nije vratio nijedan entitet za {list(kinds)}, a indeks ima {len(existing)}. "
            "Proveri izvor grafa; ništa nije obrisano."
        )

    current = {r.point_id: r for r in records}
    todo = [r for r in current.values() if existing.get(r.point_id, ("", ""))[0] != r.text_hash]
    stale = [pid for pid in existing if pid not in current]
    log.info("za embedovanje: %d od %d, za brisanje: %d", len(todo), len(current), len(stale))

    generator = EmbeddingGenerator(embedder, batch_size=batch_size)
    for chunk, vectors in generator.generate(todo):
        store.upsert(chunk, vectors)

    store.delete(stale)

    by_kind = dict(Counter(r.kind for r in current.values()))
    store.write_manifest(embedder, kinds, {"total": store.count(), **by_kind})
    return IndexReport(
        total=len(current),
        embedded=len(todo),
        unchanged=len(current) - len(todo),
        deleted=len(stale),
        seconds=time.time() - t0,
        by_kind=by_kind,
    )