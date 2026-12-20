"""Qdrant sloj: kolekcija, manifest, upis, brisanje i pretraga.

Jedna kolekcija čuva sve vrste entiteta; vrsta je u payload-u (`kind`) i
pretražuje se filterom, pa isti indeks služi i povezivanju pojmova i
pretrazi dela/osoba.

Uz kolekciju postoji mala kolekcija `<ime>__meta` sa jednim zapisom:
manifest sa opisom embedera kojim je indeks izgrađen. On se čuva u samom
Qdrantu (ne u fajlu pored koda) da bi važio i kada se indeks izgradi na
jednoj mašini, a pretražuje sa druge.
"""
from __future__ import annotations

import logging
import time
import uuid
from pathlib import Path
from typing import Iterable, Sequence

import numpy as np
from qdrant_client import QdrantClient
from qdrant_client import models as qm

from graphrag import config
from graphrag.local_search.embeddings.embedders import Embedder, fingerprint
from graphrag.local_search.models import EntityRecord

log = logging.getLogger(__name__)

_MANIFEST_ID = str(uuid.uuid5(uuid.NAMESPACE_URL, "ereignis-kg/entity-index-manifest"))
UPSERT_BATCH = 256
SCROLL_BATCH = 1000


class IndexNotBuiltError(RuntimeError):
    """Kolekcija ne postoji ili nema manifest."""


class IndexMismatchError(RuntimeError):
    """Indeks je izgrađen drugim embederom od traženog."""


class EntityStore:
    def __init__(self, client: QdrantClient, collection: str, local: bool):
        self.client = client
        self.collection = collection
        self.meta_collection = f"{collection}__meta"
        self.local = local

    # -- povezivanje --------------------------------------------------
    @classmethod
    def connect(
        cls,
        url: str | None = None,
        api_key: str | None = None,
        path: str | Path | None = None,
        collection: str | None = None,
    ) -> "EntityStore":
        """Prioritet: eksplicitni argumenti, pa EKG_QDRANT_* promenljive.
        Bez URL-a koristi se lokalni režim na disku (`path`), a ":memory:"
        daje privremenu kolekciju za testove."""
        url = url or config.QDRANT_URL
        collection = collection or config.ENTITY_COLLECTION
        if url:
            client = QdrantClient(url=url, api_key=api_key or config.QDRANT_API_KEY, timeout=60)
            return cls(client, collection, local=False)
        path = path if path is not None else config.QDRANT_PATH
        if str(path) == ":memory:":
            return cls(QdrantClient(":memory:"), collection, local=True)
        Path(path).mkdir(parents=True, exist_ok=True)
        return cls(QdrantClient(path=str(path)), collection, local=True)

    def close(self) -> None:
        self.client.close()

    def __enter__(self):
        return self

    def __exit__(self, *exc):
        self.close()

    # -- kolekcija i manifest ----------------------------------------
    def exists(self) -> bool:
        return self.client.collection_exists(self.collection)

    def _vector_size(self) -> int:
        vectors = self.client.get_collection(self.collection).config.params.vectors
        return int(vectors.size)

    def manifest(self) -> dict | None:
        if not self.client.collection_exists(self.meta_collection):
            return None
        found = self.client.retrieve(self.meta_collection, ids=[_MANIFEST_ID], with_payload=True)
        return dict(found[0].payload) if found else None

    def write_manifest(self, embedder: Embedder, kinds: Sequence[str], counts: dict) -> None:
        old = self.manifest() or {}
        now = time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime())
        payload = {
            "embedder": embedder.spec,
            "dim": int(embedder.dim),
            "kinds": sorted(set(old.get("kinds", [])) | set(kinds)),
            "counts": counts,
            "created_at": old.get("created_at", now),
            "updated_at": now,
        }
        self.client.upsert(
            self.meta_collection,
            points=[qm.PointStruct(id=_MANIFEST_ID, vector=[0.0], payload=payload)],
            wait=True,
        )

    def require_manifest(self) -> dict:
        """Manifest postojećeg indeksa; greška ako indeks nije izgrađen."""
        if not self.exists():
            raise IndexNotBuiltError(
                f"Kolekcija '{self.collection}' ne postoji. Pokreni: "
                "python -m graphrag.cli entities index"
            )
        manifest = self.manifest()
        if manifest is None:
            raise IndexMismatchError(
                f"Kolekcija '{self.collection}' nema manifest (nije izgrađena ovim modulom). "
                "Pokreni indeksiranje sa --recreate."
            )
        return manifest

    def check_compatible(self, embedder: Embedder) -> dict:
        """Vraća manifest ili baca grešku ako indeks ne odgovara embederu."""
        manifest = self.require_manifest()
        if fingerprint(manifest["embedder"]) != fingerprint(embedder.spec):
            raise IndexMismatchError(
                "Indeks je izgrađen drugim embederom.\n"
                f"  u indeksu: {fingerprint(manifest['embedder'])}\n"
                f"  traženo:   {fingerprint(embedder.spec)}\n"
                "Koristi isti embeder ili pokreni indeksiranje sa --recreate."
            )
        if self._vector_size() != int(embedder.dim):
            raise IndexMismatchError(
                f"Dimenzija indeksa ({self._vector_size()}) ne odgovara embederu ({embedder.dim})."
            )
        return manifest

    def ensure_collection(self, embedder: Embedder, recreate: bool = False) -> None:
        if recreate:
            for name in (self.collection, self.meta_collection):
                if self.client.collection_exists(name):
                    self.client.delete_collection(name)
        if self.exists():
            self.check_compatible(embedder)
            return

        self.client.create_collection(
            self.collection,
            vectors_config=qm.VectorParams(size=int(embedder.dim), distance=qm.Distance.COSINE),
        )
        # Payload indeksi su deo servera; lokalni režim ih ne koristi.
        if not self.local:
            for field in ("kind", "lang"):
                self.client.create_payload_index(
                    self.collection, field, field_schema=qm.PayloadSchemaType.KEYWORD
                )
        if not self.client.collection_exists(self.meta_collection):
            self.client.create_collection(
                self.meta_collection,
                vectors_config=qm.VectorParams(size=1, distance=qm.Distance.DOT),
            )

    # -- upis i brisanje ---------------------------------------------
    def existing(self, kinds: Iterable[str] | None = None) -> dict[str, tuple[str, str]]:
        """{point_id: (text_hash, kind)} za već indeksirane entitete."""
        flt = _kind_filter(kinds)
        out: dict[str, tuple[str, str]] = {}
        offset = None
        while True:
            points, offset = self.client.scroll(
                self.collection,
                scroll_filter=flt,
                limit=SCROLL_BATCH,
                offset=offset,
                with_payload=["text_hash", "kind"],
                with_vectors=False,
            )
            for p in points:
                payload = p.payload or {}
                out[str(p.id)] = (payload.get("text_hash", ""), payload.get("kind", ""))
            if offset is None:
                return out

    def upsert(self, records: Sequence[EntityRecord], vectors: np.ndarray) -> None:
        if len(records) != len(vectors):
            raise ValueError("broj zapisa i vektora se ne poklapa")
        for i in range(0, len(records), UPSERT_BATCH):
            chunk = records[i : i + UPSERT_BATCH]
            self.client.upsert(
                self.collection,
                points=[
                    qm.PointStruct(id=r.point_id, vector=v.tolist(), payload=r.payload())
                    for r, v in zip(chunk, vectors[i : i + UPSERT_BATCH])
                ],
                wait=True,
            )

    def delete(self, ids: Sequence[str]) -> None:
        for i in range(0, len(ids), UPSERT_BATCH):
            self.client.delete(
                self.collection,
                points_selector=qm.PointIdsList(points=list(ids[i : i + UPSERT_BATCH])),
                wait=True,
            )

    def count(self) -> int:
        return self.client.count(self.collection, exact=True).count

    # -- pretraga ----------------------------------------------------
    def search(
        self,
        vector: np.ndarray,
        k: int,
        kinds: Iterable[str] | None = None,
        score_threshold: float | None = None,
    ):
        return self.client.query_points(
            self.collection,
            query=vector.tolist(),
            query_filter=_kind_filter(kinds),
            limit=k,
            with_payload=True,
            score_threshold=score_threshold,
        ).points


def _kind_filter(kinds: Iterable[str] | None) -> qm.Filter | None:
    kinds = list(dict.fromkeys(kinds)) if kinds else []
    if not kinds:
        return None
    return qm.Filter(must=[qm.FieldCondition(key="kind", match=qm.MatchAny(any=kinds))])