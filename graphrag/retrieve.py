"""Hibridni retrieval: graf (autoritativno) + tekst (semantički).

Lanac:
  1. entity linking   pitanje -> ek:Concept (graph.ConceptLinker)
  2. podgraf          činjenice o pojmu + dokazi (subgraph.py)
  3. vektor           najbliži pasusi iz pages.jsonl (index.py)
  4. fuzija           numerisani izvori [1], [2], ... u jedan kontekst
  5. odgovor          answer.py (LLM) ili ekstraktivni stub

Režimi `graph` i `vector` postoje da bi se u evaluaciji mogli porediti
sa `hybrid`.
"""
from __future__ import annotations

import textwrap
from dataclasses import dataclass, field

from . import config
from .graph import ConceptLinker, GraphSource, open_source
from .index import PassageIndex
from .subgraph import Fact, correspondences, subgraph_for_concept

MODES = ("hybrid", "graph", "vector")


@dataclass
class Source:
    """Jedan numerisani izvor u kontekstu."""

    n: int
    kind: str                 # graf | tekst
    text: str
    url: str | None = None
    citat: str | None = None  # doslovni dokaz iz grafa porekla
    verifikacija: str | None = None
    score: float = 0.0

    def render(self) -> str:
        head = f"[{self.n}] ({self.kind})"
        body = self.text
        if self.citat:
            body += f'\n     dokaz: „{self.citat}"'
            if self.verifikacija:
                body += f" [{self.verifikacija}]"
        if self.url:
            body += f"\n     izvor: {self.url}"
        return f"{head} {body}"


@dataclass
class Context:
    question: str
    mode: str
    concepts: list = field(default_factory=list)
    sources: list[Source] = field(default_factory=list)

    def render(self) -> str:
        if not self.sources:
            return "(nema izvora)"
        return "\n".join(s.render() for s in self.sources)

    @property
    def urls(self) -> list[str]:
        seen, out = set(), []
        for s in self.sources:
            if s.url and s.url not in seen:
                seen.add(s.url)
                out.append(s.url)
        return out


class Retriever:
    def __init__(
        self,
        source: GraphSource = None,
        index: PassageIndex = None,
        load_prov: bool = False,
    ):
        self.source = source or open_source(load_prov=load_prov)
        self.linker = ConceptLinker(self.source)
        self._index = index

    @property
    def index(self) -> PassageIndex:
        if self._index is None:
            self._index = PassageIndex.load()
        return self._index

    # -----------------------------------------------------------------
    def retrieve(self, question: str, mode: str = "hybrid") -> Context:
        if mode not in MODES:
            raise ValueError(f"režim mora biti jedan od {MODES}")

        ctx = Context(question=question, mode=mode)
        n = 0

        # --- 1-2. graf -------------------------------------------------
        graph_pages: set[str] = set()
        if mode in ("hybrid", "graph"):
            ctx.concepts = self.linker.link(question)
            for hit in ctx.concepts:
                facts: list[Fact] = subgraph_for_concept(
                    self.source, hit.iri, with_evidence=self.source.has_provenance
                )
                # Paralelna mesta za prve stranice -- prevodi nemaju istu
                # paginaciju, pa je to korisno u odgovoru.
                for f in [f for f in facts if f.page][:2]:
                    facts.extend(correspondences(self.source, f.page))

                for f in facts:
                    if f.page:
                        graph_pages.add(f.page)
                    n += 1
                    ev = f.evidence[0] if f.evidence else {}
                    ctx.sources.append(
                        Source(
                            n=n,
                            kind="graf",
                            text=f'{hit.label}: {f.text}',
                            url=f.page,
                            citat=ev.get("citat"),
                            verifikacija=ev.get("ver"),
                            score=1.0,
                        )
                    )

        # --- 3. vektor -------------------------------------------------
        if mode in ("hybrid", "vector"):
            k = config.TOP_K_PASSAGES
            hits = self.index.search(question, k=k * 2 if mode == "hybrid" else k)

            # Pasusi sa stranica koje je graf već potvrdio idu gore.
            hits.sort(key=lambda h: (h[0].iri in graph_pages, h[1]), reverse=True)

            for p, score in hits[:k]:
                n += 1
                excerpt = textwrap.shorten(p.text, 600, placeholder=" ...")
                label = p.title or p.url
                ctx.sources.append(
                    Source(
                        n=n,
                        kind="tekst",
                        text=f"{label}: {excerpt}",
                        url=p.url,
                        score=score,
                    )
                )

        return ctx


# ---------------------------------------------------------------------
#  Odgovor bez LLM-a -- da lanac radi i bez API ključa
# ---------------------------------------------------------------------
def extractive_answer(ctx: Context) -> str:
    if not ctx.sources:
        return "Nema podataka u grafu ni u korpusu za ovo pitanje."
    lines = [f"Pitanje: {ctx.question}", ""]
    if ctx.concepts:
        lines.append(
            "Prepoznati pojmovi: "
            + ", ".join(f"{c.label} ({c.lang})" for c in ctx.concepts)
        )
        lines.append("")
    for s in ctx.sources[:5]:
        lines.append(s.render())
    return "\n".join(lines)
