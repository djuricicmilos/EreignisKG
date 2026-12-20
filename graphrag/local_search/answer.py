"""AnswerGenerator: odgovor na pitanje samo na osnovu konteksta iz grafa.

Model dobija pitanje i kontekst koji je sastavio LocalSearch (relacije i
dokazni isečci označeni sa [S1], [S2]...) i mora da odgovori isključivo iz
tog konteksta, uz navođenje izvora. Posle odgovora proveravamo navode:
oznaka koja ne postoji u kontekstu se prijavljuje, a u listu izvora ulaze
samo izvori koje je odgovor zaista naveo.

Klijent je `anthropic.Anthropic()` (ključ iz ANTHROPIC_API_KEY); za testove
se može proslediti bilo koji objekat sa `messages.create(...)`.
"""
from __future__ import annotations

import re
from dataclasses import dataclass
from urllib.parse import unquote

from graphrag.local_search.models import LocalSearchResult, LocalSearchSource

NO_CONTEXT = "U grafu znanja nema podataka koji se odnose na ovo pitanje."

SYSTEM_PROMPT = """\
You answer questions about Heidegger's terminology using ONLY the context \
provided in the user message. The context comes from a knowledge graph built \
from the website beyng.com. Each line is a relation between terms; indented \
lines are evidence quotes marked [S1], [S2], ... that refer to the source list.

Rules:
1. Use only facts stated in the context. Do not add knowledge of your own, \
not even well-known facts. If the context does not answer the question, or \
answers it only partly, say clearly what is missing.
2. After every claim, cite the evidence that supports it with its marker, \
each in its own brackets, e.g. [S3][S7]. Cite only markers that appear in \
the context. A claim without supporting evidence in the context must not be made.
3. Relations listed without a quote are graph facts; you may use them, but \
say that they come from the graph and give no marker.
4. Keep German, Greek, Latin and English terms exactly as written.
5. Answer in the language of the question, concisely: a short paragraph or \
two, no preamble, no repetition of the question.
"""

_CITATION = re.compile(r"\[S(\d+)\]")


@dataclass(frozen=True)
class Answer:
    text: str
    cited: tuple[LocalSearchSource, ...]      # samo izvori koje je odgovor naveo
    unknown: tuple[str, ...]                  # navedene oznake kojih nema u kontekstu
    used_llm: bool

    def render(self) -> str:
        lines = [self.text.strip()]
        if self.cited:
            lines += ["", "Izvori:"]
            lines += [f"[{s.source_id}] {unquote(s.source_uri)}" for s in self.cited]
        if self.unknown:
            lines += ["", f"UPOZORENJE: odgovor navodi oznake kojih nema u kontekstu: {', '.join(self.unknown)}"]
        return "\n".join(lines)


class AnswerGenerator:
    def __init__(self, client=None, model: str | None = None, max_tokens: int | None = None):
        from graphrag import config

        if client is None:
            import anthropic

            client = anthropic.Anthropic()
        self.client = client
        self.model = model or config.LLM_MODEL
        self.max_tokens = max_tokens or config.LLM_MAX_TOKENS

    @staticmethod
    def user_message(question: str, context: str) -> str:
        return f"Question: {question}\n\nContext from the knowledge graph:\n{context}"

    def answer(self, question: str, result: LocalSearchResult) -> Answer:
        if not result.context.strip():
            return Answer(NO_CONTEXT, (), (), used_llm=False)      # bez poziva modela

        response = self.client.messages.create(
            model=self.model,
            max_tokens=self.max_tokens,
            system=SYSTEM_PROMPT,
            messages=[{"role": "user", "content": self.user_message(question, result.context)}],
        )
        text = "".join(b.text for b in response.content if getattr(b, "type", "") == "text").strip()
        return self._check(text, result)

    @staticmethod
    def _check(text: str, result: LocalSearchResult) -> Answer:
        by_id = {s.source_id: s for s in result.sources}
        used: list[str] = []
        unknown: list[str] = []
        for n in _CITATION.findall(text):
            sid = f"S{n}"
            target = used if sid in by_id else unknown
            if sid not in target:
                target.append(sid)
        used.sort(key=lambda s: int(s[1:]))
        return Answer(text, tuple(by_id[s] for s in used), tuple(unknown), used_llm=True)