from dataclasses import dataclass
from graphrag.local_search.models import LocalSearchSource
from graphrag.local_search.models import LocalSearchResult

@dataclass(frozen=True)
class GlobalSearchSource:
    """Community Report retrieved by Global Search."""

    source_id: str
    community_id: str
    title: str
    level: str
    score: float

@dataclass(frozen=True)
class CombinedContext:
    """Context assembled from Local Search and Global Search."""

    text: str
    local_sources: tuple[LocalSearchSource, ...]
    global_sources: tuple[GlobalSearchSource, ...]

@dataclass(frozen=True)
class CombinedAnswer:
    """Answer generated from combined Local and Global Search context."""

    text: str
    cited_local: tuple[LocalSearchSource, ...]
    cited_global: tuple[GlobalSearchSource, ...]
    unknown: tuple[str, ...]
    used_llm: bool

    def render(self) -> str:
        from urllib.parse import unquote

        lines = [self.text.strip()]

        if self.cited_local:
            lines += ["", "Local Search izvori:"]
            lines += [
                f"[{s.source_id}] {unquote(s.source_uri)}"
                for s in self.cited_local
            ]

        if self.cited_global:
            lines += ["", "Global Search izvori:"]
            lines += [
                f"[{s.source_id}] {s.title} "
                f"(Community ID: {s.community_id}, level: {s.level})"
                for s in self.cited_global
            ]

        if self.unknown:
            lines += [
                "",
                "UPOZORENJE: odgovor navodi oznake kojih nema u kontekstu: "
                + ", ".join(self.unknown),
            ]

        return "\n".join(lines)

@dataclass(frozen=True)
class CombinedSearchResult:
    """Complete result of a Combined Search execution."""

    local_result: LocalSearchResult
    global_results: list[dict]
    combined_context: CombinedContext
    answer: CombinedAnswer