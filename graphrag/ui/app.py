
"""Streamlit interface for EreignisKG Combined Search."""

import streamlit as st

from graphrag.combined_search.answer import CombinedAnswerGenerator
from graphrag.combined_search.orchestrator import (
    CombinedSearchOrchestrator,
)
from graphrag.global_search import GlobalSearch
from graphrag.local_search.retrieval.pipeline import build_pipeline

import argparse

parser = argparse.ArgumentParser()
parser.add_argument(
    "--llm-provider",
    choices=["local", "remote"],
    default="local",
    help="LLM provider: local (Ollama) or remote (Anthropic)",
)
args = parser.parse_args()

st.set_page_config(
    page_title="EreignisKG - Combined Search",
    page_icon="📚",
    layout="wide",
)

st.title("EreignisKG")
st.caption("Combined Local and Global Search")

@st.cache_resource(show_spinner="Initializing search components...")
def get_orchestrator(provider):
    """Initialize and cache search components."""

    local_pipeline = build_pipeline(
        linker_kind="hybrid",
        load_prov=False,
    )

    try:
        global_search = GlobalSearch()
        answer_generator = CombinedAnswerGenerator(provider=provider)

        return CombinedSearchOrchestrator(
            local_pipeline=local_pipeline,
            global_search=global_search,
            answer_generator=answer_generator,
            top_k=5,
            level="all",
        )

    except Exception:
        local_pipeline.close()
        raise


def display_sources(answer):
    """Display sources cited in the generated answer."""

    if answer.cited_local:
        with st.expander(
            f"Local Search sources ({len(answer.cited_local)})"
        ):
            for source in answer.cited_local:
                st.markdown(f"**[{source.source_id}]**")
                st.code(source.source_uri, language=None)

    if answer.cited_global:
        with st.expander(
            f"Global Search reports ({len(answer.cited_global)})"
        ):
            for source in answer.cited_global:
                st.markdown(
                    f"**[{source.source_id}] {source.title}**"
                )
                st.caption(
                    f"Community ID: {source.community_id} | "
                    f"Level: {source.level} | "
                    f"Similarity: {source.score:.4f}"
                )

    if answer.unknown:
        st.warning(
            "The answer contains unknown citation markers: "
            + ", ".join(answer.unknown)
        )

    if not answer.cited_local and not answer.cited_global:
        st.caption("No sources were cited in this answer.")


def display_message(message):
    """Render one message from conversation history."""

    with st.chat_message(message["role"]):

        if message["role"] == "user":
            st.markdown(message["content"])
            return

        if message["role"] == "assistant":
            answer = message.get("answer")

            debug_result = message.get("debug_result")

            if debug_result is not None and st.session_state.debug_mode:
                display_debug(debug_result)

        if "error" in message:
            st.error(message["error"])
            return

        st.markdown(message["content"])

        answer = message.get("answer")

        if answer is not None:
            display_sources(answer)

def display_debug(result):
    """Display intermediate Combined Search results."""

    local = result.local_result
    global_results = result.global_results
    combined = result.combined_context

    with st.expander("Debug: Local Search", expanded=False):
        st.subheader("Execution details")

        col1, col2, col3 = st.columns(3)
        col1.metric("Relationships", len(local.relationships))
        col2.metric("Sources", len(local.sources))
        col3.metric("Context", f"{len(local.context):,} chars")

        st.subheader("Relationships")
        for relationship in local.relationships:
            st.write(relationship)

        st.subheader("Source excerpts and context")
        st.text(local.context)

    with st.expander("Debug: Global Search", expanded=False):
        st.metric("Community Reports", len(global_results))

        for index, report in enumerate(global_results, start=1):
            st.markdown(
                f"### G{index}: {report.get('title', '')}"
            )
            st.caption(
                f"Community: {report.get('community_id')} | "
                f"Level: {report.get('level')} | "
                f"Similarity: {report.get('score', 0):.4f}"
            )
            st.json(report.get("report", {}))

    with st.expander("Debug: Combined Context", expanded=False):
        col1, col2 = st.columns(2)
        col1.metric(
            "Local sources",
            len(combined.local_sources),
        )
        col2.metric(
            "Global sources",
            len(combined.global_sources),
        )

        st.metric(
            "Total context length",
            f"{len(combined.text):,} characters",
        )

        st.text(combined.text)

# Initialize conversation history.
if "messages" not in st.session_state:
    st.session_state.messages = []


# Sidebar.
with st.sidebar:
    st.header("Settings")

    st.session_state.debug_mode = st.checkbox(
        "Show debug information",
        value=False,
    )

    st.divider()

    if st.button("Clear conversation", use_container_width=True):
        st.session_state.messages = []
        st.rerun()


# Display conversation history.
for message in st.session_state.messages:
    display_message(message)


# Handle a new question.
if question := st.chat_input("Ask a question about Heidegger's terminology..."):

    # Store and display the user's message.
    user_message = {
        "role": "user",
        "content": question,
    }

    st.session_state.messages.append(user_message)
    display_message(user_message)

    # Generate and display the answer.
    with st.chat_message("assistant"):

        try:
            with st.spinner(
                "Searching the knowledge graph and generating an answer..."
            ):
                orchestrator = get_orchestrator(args.llm_provider)
                result = orchestrator.ask_with_details(question)
                answer = result.answer

            st.markdown(answer.text)
            display_sources(answer)

            st.session_state.messages.append(
                {
                    "role": "assistant",
                    "content": answer.text,
                    "answer": answer,
                    "debug_result": result,
                }
            )

        except Exception as exc:
            error_message = str(exc)
            st.error(f"An error occurred: {error_message}")

            st.session_state.messages.append(
                {
                    "role": "assistant",
                    "content": "",
                    "error": error_message,
                }
            )
