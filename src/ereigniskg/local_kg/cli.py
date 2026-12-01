from __future__ import annotations

import argparse
import logging
import os
import statistics
from collections import Counter

from dotenv import load_dotenv

from .chunking import chunk_pages
from .extraction import run_extraction_from_env
from .graph import load_graph
from .io_utils import load_pages, write_jsonl
from .sqlite_links import export_sqlite_links, inspect_sqlite
from dataclasses import asdict

def _configure_logging(verbose: bool) -> None:
    logging.basicConfig(
        level=logging.DEBUG if verbose else logging.INFO,
        format="%(asctime)s | %(levelname)s | %(name)s | %(message)s",
    )


def _add_common(parser: argparse.ArgumentParser) -> None:
    parser.add_argument("--verbose", action="store_true", help="Enable debug logs")


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="ereignis-kg",
        description="Chunk beyng.com pages, extract entities/relations, and load a Neo4j graph.",
    )

    subparsers = parser.add_subparsers(dest="command", required=True)
    
    chunk = subparsers.add_parser("chunk", help="Split pages into token-limited chunks")
    chunk.add_argument("--pages", required=True, help="Path to pages JSONL")
    chunk.add_argument("--output", required=True, help="Output chunks JSONL")
    chunk.add_argument("--max-tokens", type=int, default=700)
    chunk.add_argument("--overlap-tokens", type=int, default=100)
    chunk.add_argument("--encoding", default=None)
    _add_common(chunk)

    profile = subparsers.add_parser("profile", help="Inspect a pages JSONL file")
    profile.add_argument("--pages", required=True, help="Path to pages JSONL")
    profile.add_argument("--max-tokens", type=int, default=None)
    profile.add_argument("--overlap-tokens", type=int, default=100)
    profile.add_argument("--encoding", default=None)
    _add_common(profile)

    links = subparsers.add_parser("extract-links", help="Extract hyperlinks from downloaded HTML")
    links.add_argument("--pages", required=True, help="Path to pages JSONL")
    links.add_argument("--html-root", required=True, help="Directory containing local_path files")
    links.add_argument("--output", required=True, help="Output links JSONL")
    links.add_argument("--base-domain", default="beyng.com")
    links.add_argument("--include-external", action="store_true")
    _add_common(links)

    inspect_db = subparsers.add_parser("inspect-sqlite", help="Show SQLite tables and columns")
    inspect_db.add_argument("--db", required=True, help="Path to crawler SQLite database")
    _add_common(inspect_db)

    sqlite_export = subparsers.add_parser("export-sqlite-links", help="Export URL-to-URL links from SQLite")
    sqlite_export.add_argument("--db", required=True, help="Path to crawler SQLite database")
    sqlite_export.add_argument("--table", required=True)
    sqlite_export.add_argument("--source-column", required=True)
    sqlite_export.add_argument("--target-column", required=True)
    sqlite_export.add_argument("--anchor-column", default=None)
    sqlite_export.add_argument("--href-column", default=None)
    sqlite_export.add_argument("--output", required=True)
    sqlite_export.add_argument("--base-domain", default="beyng.com")
    sqlite_export.add_argument("--include-external", action="store_true")
    _add_common(sqlite_export)

    extract = subparsers.add_parser("extract", help="Chunk pages and call the structured-output LLM")
    extract.add_argument("--chunks", required=True, help="Path to chunks JSONL")
    extract.add_argument("--output", required=True, help="Append-only extraction/checkpoint JSONL")
    extract.add_argument("--limit-chunks", type=int, default=None, help="Process only the first N chunks")
    _add_common(extract)

    graph = subparsers.add_parser("build-graph", help="Load pages, links and extractions into Neo4j")
    graph.add_argument("--pages", required=True, help="Path to pages JSONL")
    graph.add_argument("--extractions", required=True, help="Path to extraction JSONL")
    graph.add_argument("--links", default=None, help="Optional normalized links JSONL")
    graph.add_argument("--batch-size", type=int, default=None)
    graph.add_argument("--include-external-links", action="store_true")
    _add_common(graph)
    return parser


def _profile(args: argparse.Namespace) -> None:
    pages = load_pages(args.pages)
    page_types = Counter(page.page_type for page in pages)
    lengths = [len(page.text) for page in pages]
    print(f"Pages: {len(pages):,}")
    print(f"Unique URLs: {len({page.url for page in pages}):,}")
    print(f"Total text characters: {sum(lengths):,}")
    if lengths:
        print(f"Mean / median / maximum chars: {statistics.mean(lengths):,.1f} / {statistics.median(lengths):,.1f} / {max(lengths):,}")
    print("Page types:")
    for kind, count in page_types.most_common():
        print(f"  {kind or 'unknown'}: {count:,}")

    if args.max_tokens:
        encoding = args.encoding or os.getenv("TOKENIZER_ENCODING", "cl100k_base")
        chunks = chunk_pages(
            pages,
            max_tokens=args.max_tokens,
            overlap_tokens=args.overlap_tokens,
            encoding_name=encoding,
        )
        print(f"Estimated chunks at max_tokens={args.max_tokens}: {len(chunks):,}")
        if chunks:
            token_counts = [chunk.token_count for chunk in chunks]
            print(
                "Chunk tokens (mean / median / maximum): "
                f"{statistics.mean(token_counts):.1f} / {statistics.median(token_counts):.1f} / {max(token_counts)}"
            )


def _chunk(args: argparse.Namespace) -> None:
    pages = load_pages(args.pages)

    encoding = args.encoding or os.getenv(
        "TOKENIZER_ENCODING",
        "cl100k_base",
    )

    chunks = chunk_pages(
        pages,
        max_tokens=args.max_tokens,
        overlap_tokens=args.overlap_tokens,
        encoding_name=encoding,
    )

    write_jsonl(args.output, [asdict(chunk) for chunk in chunks])

    token_counts = [chunk.token_count for chunk in chunks]

    print("Chunking:")
    print(f"  Pages loaded: {len(pages):,}")
    print(f"  Chunks generated: {len(chunks):,}")
    print(f"  Output: {args.output}")

    if token_counts:
        print(f"  Mean tokens: {statistics.mean(token_counts):.1f}")
        print(f"  Median tokens: {statistics.median(token_counts):.1f}")
        print(f"  Maximum tokens: {max(token_counts):,}")

def main() -> None:
    load_dotenv()
    parser = build_parser()
    args = parser.parse_args()
    _configure_logging(args.verbose)

    if args.command == "profile":
        _profile(args)
        return

    if args.command == "chunk":
        _chunk(args)
        return

    if args.command == "inspect-sqlite":
        for item in inspect_sqlite(args.db):
            print(f"\n{item['table']}")
            for column in item["columns"]:
                print(f"  {column['name']}: {column['type']}")
        return

    if args.command == "export-sqlite-links":
        result = export_sqlite_links(
            db_path=args.db,
            table=args.table,
            source_column=args.source_column,
            target_column=args.target_column,
            anchor_column=args.anchor_column,
            href_column=args.href_column,
            output_path=args.output,
            base_domain=args.base_domain,
            include_external=args.include_external,
        )
        print("SQLite link export:")
        for key, value in result.items():
            print(f"  {key}: {value:,}")
        return

    if args.command == "extract":
        result = run_extraction_from_env(
            chunks_path=args.chunks,
            output_path=args.output,
            limit_chunks=args.limit_chunks,
        )
        print("LLM extraction:")
        for key, value in result.items():
            print(f"  {key}: {value:,}")
        return

    if args.command == "build-graph":
        result = load_graph(
            pages_path=args.pages,
            extractions_path=args.extractions,
            links_path=args.links,
            uri=os.getenv("NEO4J_URI", ""),
            user=os.getenv("NEO4J_USER", ""),
            password=os.getenv("NEO4J_PASSWORD", ""),
            database=os.getenv("NEO4J_DATABASE", "neo4j"),
            batch_size=args.batch_size or int(os.getenv("NEO4J_BATCH_SIZE", "500")),
            include_external_links=args.include_external_links,
        )
        print("Neo4j load:")
        for key, value in result.items():
            print(f"  {key}: {value:,}")
        return

    parser.error(f"Unknown command: {args.command}")


if __name__ == "__main__":
    main()
