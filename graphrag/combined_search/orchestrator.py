"""Orchestrator for combined Local and Global Search."""

from graphrag.combined_search.answer import CombinedAnswerGenerator
from graphrag.combined_search.context import build_combined_context
from graphrag.combined_search.models import (
    CombinedAnswer,
    CombinedSearchResult,
)
from graphrag.global_search import GlobalSearch
from graphrag.local_search.retrieval.pipeline import LocalSearchPipeline

class CombinedSearchOrchestrator:
    """Coordinates Local Search, Global Search and answer generation."""

    def __init__(
        self,
        local_pipeline: LocalSearchPipeline,
        global_search: GlobalSearch,
        answer_generator: CombinedAnswerGenerator,
        top_k: int = 5,
        level: str = "all",
    ):
        if top_k < 1:
            raise ValueError("top_k must be greater than 0")

        if level not in {"all", "coarse", "fine"}:
            raise ValueError(
                "level must be one of: 'all', 'coarse', 'fine'"
            )

        self.local_pipeline = local_pipeline
        self.global_search = global_search
        self.answer_generator = answer_generator
        self.top_k = top_k
        self.level = level

    def ask(self, question: str) -> CombinedAnswer:
        """Search both indexes and generate one combined answer."""

        return self.ask_with_details(question).answer


    def ask_with_details(self, question: str) -> CombinedSearchResult:
        """Execute Combined Search and return all intermediate results."""

        if not question or not question.strip():
            raise ValueError("Question must not be empty")

        question = question.strip()

        local_result = self.local_pipeline.search(question)

        global_results = self.global_search.search(
            query=question,
            k=self.top_k,
            level=self.level,
        )

        combined_context = build_combined_context(
            local_result=local_result,
            global_results=global_results,
        )

        answer = self.answer_generator.answer(
            question=question,
            context=combined_context,
        )

        return CombinedSearchResult(
            local_result=local_result,
            global_results=global_results,
            combined_context=combined_context,
            answer=answer,
        )