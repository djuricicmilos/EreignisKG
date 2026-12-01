from __future__ import annotations

import logging
import re
import sqlite3
from pathlib import Path
from typing import Any

from .io_utils import write_jsonl
from .links import normalize_link_record

logger = logging.getLogger(__name__)
_IDENTIFIER = re.compile(r"^[A-Za-z_][A-Za-z0-9_]*$")


def _identifier(value: str) -> str:
    if not _IDENTIFIER.fullmatch(value):
        raise ValueError(f"Unsafe SQLite identifier: {value!r}")
    return f'"{value}"'


def _connect_readonly(db_path: str | Path) -> sqlite3.Connection:
    path = Path(db_path).resolve()
    if not path.is_file():
        raise FileNotFoundError(path)
    uri = f"{path.as_uri()}?mode=ro"
    connection = sqlite3.connect(uri, uri=True)
    connection.row_factory = sqlite3.Row
    return connection


def inspect_sqlite(db_path: str | Path) -> list[dict[str, Any]]:
    result: list[dict[str, Any]] = []
    with _connect_readonly(db_path) as connection:
        tables = connection.execute(
            "SELECT name FROM sqlite_master WHERE type='table' AND name NOT LIKE 'sqlite_%' ORDER BY name"
        ).fetchall()
        for table_row in tables:
            table = str(table_row["name"])
            # Table identifiers are obtained from sqlite_master, then still quoted defensively.
            columns = connection.execute(f"PRAGMA table_info({_identifier(table)})").fetchall()
            result.append(
                {
                    "table": table,
                    "columns": [
                        {"name": str(column["name"]), "type": str(column["type"] or "")}
                        for column in columns
                    ],
                }
            )
    return result


def export_sqlite_links(
    *,
    db_path: str | Path,
    table: str,
    source_column: str,
    target_column: str,
    output_path: str | Path,
    anchor_column: str | None = None,
    href_column: str | None = None,
    base_domain: str = "beyng.com",
    include_external: bool = False,
) -> dict[str, int]:
    table_sql = _identifier(table)
    source_sql = _identifier(source_column)
    target_sql = _identifier(target_column)
    anchor_sql = _identifier(anchor_column) if anchor_column else "NULL"
    href_sql = _identifier(href_column) if href_column else target_sql
    query = (
        f"SELECT {source_sql} AS source_url, {target_sql} AS target_url, "
        f"{anchor_sql} AS anchor_text, {href_sql} AS href FROM {table_sql} "
        f"WHERE {source_sql} IS NOT NULL AND {target_sql} IS NOT NULL"
    )

    aggregated: dict[str, dict[str, Any]] = {}
    read_count = 0
    skipped = 0
    with _connect_readonly(db_path) as connection:
        cursor = connection.execute(query)
        for row in cursor:
            read_count += 1
            raw = {
                "source_url": str(row["source_url"]),
                "target_url": str(row["target_url"]),
                "href": str(row["href"]),
                "anchor_text": str(row["anchor_text"] or ""),
            }
            normalized = normalize_link_record(
                raw,
                base_domain=base_domain,
                include_external=include_external,
            )
            if not normalized:
                skipped += 1
                continue
            link_id = str(normalized["link_id"])
            if link_id in aggregated:
                aggregated[link_id]["occurrences"] = int(aggregated[link_id]["occurrences"]) + 1
            else:
                normalized["occurrences"] = 1
                aggregated[link_id] = normalized

    written = write_jsonl(output_path, aggregated.values())
    return {"sqlite_rows_read": read_count, "unique_links_written": written, "rows_skipped": skipped}
