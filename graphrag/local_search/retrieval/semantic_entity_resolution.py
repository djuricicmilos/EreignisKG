"""Query pipeline: pitanje -> embedding -> Qdrant -> EntityHit."""
from __future__ import annotations

import logging
import re
from typing import Iterable

from graphrag import config
from graphrag.local_search.embeddings.embedders import Embedder, embedder_from_spec
from graphrag.local_search.models import EntityHit
from graphrag.local_search.storage.vector_store import EntityStore

log = logging.getLogger(__name__)

MAX_QUERY_CHARS = 2000
_WS = re.compile(r"\s+")


def normalize_query(q: str) -> str:
    return _WS.sub(" ", q or "").strip()[:MAX_QUERY_CHARS]


class EntitySearch:
    """Semantička pretraga entiteta nad izgrađenim indeksom.

    Ako `embedder` nije zadat, pravi se iz manifesta indeksa -- upit se
    tako uvek embeduje istim modelom (i istim prefiksima) kao dokumenti.
    Ako je zadat, mora se poklapati sa indeksom, inače se baca
    IndexMismatchError.
    """

    def __init__(self, store: EntityStore, embedder: Embedder | None = None):
        self.store = store
        if embedder is None:
            manifest = store.require_manifest()
            embedder = embedder_from_spec(manifest["embedder"])
        store.check_compatible(embedder)
        self.embedder = embedder

    def search(
        self,
        query: str,
        k: int = 5,
        kinds: Iterable[str] | None = None,
        min_score: float | None = None,
        margin: float | None = None,
    ) -> list[EntityHit]:
        """Najbliži entiteti, od najboljeg.

        kinds      ograničava na vrste (npr. ("Concept",)); None = sve
        min_score  odbacuje pogotke sa kosinusnom sličnošću ispod praga
        margin     zadržava samo pogotke do `margin` ispod najboljeg;
                   to je prag koji ne zavisi od modela
        """
        q = normalize_query(query)
        if not q or k <= 0:
            return []
        min_score = config.ENTITY_MIN_SCORE if min_score is None else min_score
        margin = config.ENTITY_SCORE_MARGIN if margin is None else margin

        points = self.store.search(
            self.embedder.embed_query(q), k=k, kinds=kinds, score_threshold=min_score
        )
        hits = [
            EntityHit(
                iri=p.payload["iri"],
                kind=p.payload["kind"],
                label=p.payload.get("label", ""),
                lang=p.payload.get("lang", ""),
                score=float(p.score),
                text=p.payload.get("text", ""),
                payload=dict(p.payload),
            )
            for p in points
        ]
        hits.sort(key=lambda h: h.score, reverse=True)
        if margin is not None and hits:
            floor = hits[0].score - margin
            hits = [h for h in hits if h.score >= floor]
        return hits