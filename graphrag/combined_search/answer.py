"""Answer generation based on combined Local and Global Search context."""

import json
import os
import re

import urllib

from graphrag import config
from graphrag.combined_search.models import (
    CombinedAnswer,
    CombinedContext,
)

NO_CONTEXT = "U grafu znanja nema podataka koji se odnose na ovo pitanje."

SYSTEM_PROMPT = """\
You answer questions about Heidegger's terminology using ONLY the context
provided in the user message. The context comes from a knowledge graph built
from the website beyng.com and its Community Reports.

The context contains two types of evidence:
- [S1], [S2], ... refer to source excerpts and graph evidence from Local Search.
- [G1], [G2], ... refer to synthesized Community Reports from Global Search.

Rules:
1. Use only information stated in the provided context. Do not add knowledge
   of your own, even if it is well-known.
2. After every factual claim, cite the supporting evidence using its marker.
   Use only markers that appear in the context.
3. [S] markers refer to Local Search evidence. These may include direct
   excerpts from source texts or graph relationships.
4. [G] markers refer to synthesized Community Reports, not directly to
   original source texts. Do not present their interpretations as direct
   quotations or independently verified facts.
5. If Local and Global Search provide different or apparently conflicting
   information, describe the difference rather than resolving it yourself.
6. If the context answers the question only partly, clearly explain what
   information is missing.
7. Keep German, Greek, Latin and English terms exactly as written.
8. Answer in the language of the question, concisely: a short paragraph
   or two, without a preamble or repetition of the question.
"""

_CITATION = re.compile(r"\[(S|G)(\d+)\]")

class CombinedAnswerGenerator:
    def __init__(
        self,
        provider: str = "local",
        model: str | None = None,
        max_tokens: int | None = None,
        base_url: str | None = None,
        num_ctx: int = 4096,
        timeout: int = 300,
        urlopen=None,
    ):
        if provider not in {"local", "remote"}:
            raise ValueError(
                f"Unsupported LLM provider: {provider}"
            )

        self.provider = provider

        if provider == "local":
            self.base_url = (
                base_url or os.getenv(
                    "OLLAMA_BASE_URL",
                    "http://localhost:11434",
                )
            ).rstrip("/")
            self.model = model or "qwen2.5:7b"
            self.max_tokens = max_tokens or 512
            self.num_ctx = num_ctx
            self.timeout = timeout
            self.urlopen = urlopen or urllib.request.urlopen

        else:
            import anthropic

            self.client = anthropic.Anthropic()
            self.model = model or config.LLM_MODEL
            self.max_tokens = max_tokens or config.LLM_MAX_TOKENS

    @staticmethod
    def user_message(question: str, context: str) -> str:
        return (
            f"Question: {question}\n\n"
            f"Combined context from the knowledge graph:\n{context}"
        )

    def _answer_remote(
        self,
        question: str,
        context: CombinedContext,
    ) -> CombinedAnswer:

        if not context.text.strip():
            return CombinedAnswer(NO_CONTEXT, (), (), (), used_llm=False)

        response = self.client.messages.create(
            model=self.model,
            max_tokens=self.max_tokens,
            system=SYSTEM_PROMPT,
            messages=[
                {
                    "role": "user",
                    "content": self.user_message(question, context.text),
                }
            ],
        )

        text = "".join(
            block.text
            for block in response.content
            if getattr(block, "type", "") == "text"
        ).strip()

        return self._check(text, context)

    def _answer_local(
        self,
        question: str,
        context: CombinedContext,
    ) -> CombinedAnswer:

        if not context.text.strip():
            return CombinedAnswer(NO_CONTEXT, (), (), (), used_llm=False)

        payload = {
            "model": self.model,
            "messages": [
                {
                    "role": "system",
                    "content": SYSTEM_PROMPT,
                },
                {
                    "role": "user",
                    "content": self.user_message(question, context.text),
                },
            ],
            "stream": False,
            "options": {
                "num_ctx": self.num_ctx,
                "num_predict": self.max_tokens,
            },
        }

        request = urllib.request.Request(
            url=f"{self.base_url}/api/chat",
            data=json.dumps(payload).encode("utf-8"),
            headers={"Content-Type": "application/json"},
            method="POST",
        )

        try:
            with self.urlopen(request, timeout=self.timeout) as response:
                result = json.loads(response.read().decode("utf-8"))

        except urllib.error.HTTPError as exc:
            error_body = exc.read().decode("utf-8", errors="replace")
            raise RuntimeError(
                f"Ollama API returned HTTP {exc.code}: {error_body}"
            ) from exc

        except urllib.error.URLError as exc:
            raise RuntimeError(
                f"Could not connect to Ollama at {self.base_url}: {exc.reason}"
            ) from exc

        text = result.get("message", {}).get("content", "").strip()

        if not text:
            raise RuntimeError(
                "Ollama returned an empty response."
            )

        return self._check(text, context)

    def answer(
        self,
        question: str,
        context: CombinedContext,
    ) -> CombinedAnswer:

        if not context.text.strip():
            return CombinedAnswer(
                NO_CONTEXT, (), (), (), used_llm=False
            )

        if self.provider == "local":
            return self._answer_local(question, context)

        return self._answer_remote(question, context)

    @staticmethod
    def _check(
        text: str,
        context: CombinedContext,
    ) -> CombinedAnswer:

        local_by_id = {
            source.source_id: source
            for source in context.local_sources
        }

        global_by_id = {
            source.source_id: source
            for source in context.global_sources
        }

        used_local = set()
        used_global = set()
        unknown = set()

        for source_type, number in _CITATION.findall(text):
            source_id = f"{source_type}{number}"

            if source_type == "S":
                if source_id in local_by_id:
                    used_local.add(source_id)
                else:
                    unknown.add(source_id)

            elif source_type == "G":
                if source_id in global_by_id:
                    used_global.add(source_id)
                else:
                    unknown.add(source_id)

        cited_local = tuple(
            local_by_id[source_id]
            for source_id in sorted(
                used_local,
                key=lambda value: int(value[1:]),
            )
        )

        cited_global = tuple(
            global_by_id[source_id]
            for source_id in sorted(
                used_global,
                key=lambda value: int(value[1:]),
            )
        )

        return CombinedAnswer(
            text=text,
            cited_local=cited_local,
            cited_global=cited_global,
            unknown=tuple(
                sorted(
                    unknown,
                    key=lambda value: (value[0], int(value[1:])),
                )
            ),
            used_llm=True,
        )