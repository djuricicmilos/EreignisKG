from graphrag.local_search.models import LocalSearchResult
from graphrag.combined_search.models import (
    CombinedContext,
    GlobalSearchSource,
)

def build_combined_context(
    local_result: LocalSearchResult,
    global_results: list[dict],
) -> CombinedContext:
    """Combine Local Search and Global Search results into one context."""

    local_sources = local_result.sources
    global_sources = []

    sections = []

    # Local Search context
    if local_result.context.strip():
        sections.append(
            "=== LOCAL SEARCH: GRAPH EVIDENCE ===\n"
            "The following context contains graph relationships "
            "and supporting source excerpts.\n\n"
            f"{local_result.context}"
        )

    # Global Search context
    if global_results:
        global_sections = []

        for index, result in enumerate(global_results, start=1):
            report = result.get("report", {})

            source_id = f"G{index}"

            source = GlobalSearchSource(
                source_id=source_id,
                community_id=str(result.get("community_id", "")),
                title=str(result.get("title", "")),
                level=str(result.get("level", "")),
                score=float(result.get("score", 0.0)),
            )
            global_sources.append(source)

            report_lines = [
                f"[{source_id}] Community Report",
                f"Community ID: {source.community_id}",
                f"Title: {source.title}",
                f"Level: {source.level}",
                f"Similarity score: {source.score:.4f}",
            ]

            summary = report.get("summary")
            if summary:
                report_lines.extend([
                    "",
                    "Summary:",
                    str(summary),
                ])

            findings = report.get("findings", [])
            if findings:
                report_lines.extend(["", "Findings:"])

                for finding in findings:
                    finding_summary = finding.get("summary")
                    finding_explanation = finding.get("explanation")

                    if finding_summary:
                        report_lines.append(f"- {finding_summary}")

                    if finding_explanation:
                        report_lines.append(
                            f"  Explanation: {finding_explanation}"
                        )

            global_sections.append("\n".join(report_lines))

        sections.append(
            "=== GLOBAL SEARCH: COMMUNITY REPORTS ===\n"
            "The following reports summarize groups of related concepts. "
            "They provide synthesized interpretations, not direct "
            "evidence from the original source texts.\n\n"
            + "\n\n".join(global_sections)
        )

    return CombinedContext(
        text="\n\n".join(sections),
        local_sources=local_sources,
        global_sources=tuple(global_sources),
    )