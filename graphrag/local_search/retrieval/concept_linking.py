"""Povezivanje pitanja sa pojmovima: semantički i hibridni linker.

Oba imaju isti interfejs kao `graph.ConceptLinker` (`link(pitanje, limit)`
-> [ConceptHit]), pa se mogu ubaciti u `Retriever(linker=...)` bez drugih
izmena u retrievalu.

Zašto hibrid, a ne samo vektori: kada je pojam u pitanju napisan doslovno
("Seyn"), leksičko poklapanje je tačnije od bilo kog modela -- naročito jer
pipeline svesno razlikuje Sein/Seyn, što dva bliska vektora lako pomešaju
(u proveri sa e5 su im sličnosti bile 0.865 i 0.863). Semantički pogoci
dopunjuju ono što leksikon ne vidi: prevode, opisna pitanja i izraze koji
nisu oznake nijednog pojma.
"""
from __future__ import annotations

import logging

from graphrag import config
from graphrag.graph import ConceptHit
from graphrag.local_search.models import CONCEPT
from graphrag.local_search.retrieval.semantic_entity_resolution import EntitySearch

from graphrag.local_search.storage.vector_store import EntityStore

log = logging.getLogger(__name__)

class SemanticConceptLinker:
    def __init__(
        self,
        search: EntitySearch,
        min_score: float | None = None,
        margin: float | None = None,
    ):
        self.search = search
        self.min_score = min_score
        self.margin = margin

    def link(self, question: str, limit: int | None = None) -> list[ConceptHit]:
        limit = limit or config.TOP_K_CONCEPTS
        hits = self.search.search(
            question,
            k=limit,
            kinds=(CONCEPT,),
            min_score=self.min_score,
            margin=self.margin,
        )
        return [
            ConceptHit(
                iri=h.iri,
                label=h.label,
                lang=h.lang,
                matched=f"semantic:{h.score:.3f}",
                exact=False,
                score=h.score,
                via="semantic",
            )
            for h in hits
        ]


class HybridConceptLinker:
    """Leksički pogoci su autoritativni; semantički ih dopunjuju.

    mode="fallback" (podrazumevano): semantika se koristi samo kada
        leksikon ne nađe nijedan pojam, npr. "Šta je enowning?". Ako je
        pojam u pitanju napisan doslovno, vektori mu ništa ne dodaju, a
        uvek vrate nešto -- i za besmislena pitanja. Provera sa pravim
        modelom (e5) je pokazala da sličnost najboljeg pogotka za pitanja
        o pojmovima (0.76-0.87) i za pitanja koja nemaju veze sa grafom
        (0.73-0.81) se preklapaju, pa se tu ne može osloniti na prag.
    mode="always": semantički pogoci se dodaju i kada leksički postoje;
        `semantic_reserve` mesta od `limit` je rezervisano za njih. Ima
        smisla tek kada su min_score/margin kalibrisani (`entities eval`).

    Ako semantička pretraga ne uspe (Qdrant nedostupan), vraćaju se samo
    leksički pogoci.
    """

    MODES = ("fallback", "always")

    def __init__(
        self,
        lexical,
        semantic: SemanticConceptLinker,
        mode: str | None = None,
        semantic_reserve: int | None = None,
    ):
        mode = mode or config.ENTITY_HYBRID_MODE
        if mode not in self.MODES:
            raise ValueError(f"mode mora biti jedan od {self.MODES}")
        self.lexical = lexical
        self.semantic = semantic
        self.mode = mode
        self.reserve = config.ENTITY_SEMANTIC_RESERVE if semantic_reserve is None else semantic_reserve

    def _semantic(self, question: str, limit: int) -> list[ConceptHit]:
        try:
            return self.semantic.link(question, limit=limit)
        except Exception:
            log.warning("semantička pretraga nije uspela; samo leksički pogoci", exc_info=True)
            return []

    def link(self, question: str, limit: int | None = None) -> list[ConceptHit]:
        limit = limit or config.TOP_K_CONCEPTS
        lexical = self.lexical.link(question, limit=limit)
        if self.mode == "fallback":
            return lexical[:limit] if lexical else self._semantic(question, limit)[:limit]

        semantic = self._semantic(question, limit)
        reserve = min(self.reserve, len(semantic), limit)
        out: list[ConceptHit] = []
        seen: set[str] = set()

        def take(hits, room):
            for h in hits:
                if len(out) >= room:
                    break
                if h.iri not in seen:
                    seen.add(h.iri)
                    out.append(h)

        take(lexical, limit - reserve)      # leksički, ali ostavi mesta
        take(semantic, limit)               # semantički
        take(lexical, limit)                # ako semantičkih nema dovoljno
        return out


def build_linker(kind: str, source, store=None):
    """Fabrika za CLI: kind je lexical | semantic | hybrid.

    Za semantic i hybrid se otvara Qdrant (EKG_QDRANT_URL ili lokalni
    režim); embeder se uzima iz manifesta indeksa."""
    from ...graph import ConceptLinker

    lexical = ConceptLinker(source)
    if kind == "lexical":
        return lexical
    if kind not in ("semantic", "hybrid"):
        raise ValueError(f"linker mora biti lexical, semantic ili hybrid, ne {kind!r}")

    semantic = SemanticConceptLinker(EntitySearch(store or EntityStore.connect()))
    return semantic if kind == "semantic" else HybridConceptLinker(lexical, semantic)