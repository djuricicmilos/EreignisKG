from __future__ import annotations

import json
import logging
from pathlib import Path
from typing import Any, Iterable, Iterator

from pydantic import ValidationError

from .models import PageRecord

logger = logging.getLogger(__name__)


def iter_jsonl(path: str | Path) -> Iterator[dict[str, Any]]:
    """Stream JSON objects from a JSONL file and report exact malformed line numbers."""
    file_path = Path(path)
    with file_path.open("r", encoding="utf-8-sig") as handle:
        for line_number, line in enumerate(handle, start=1):
            if not line.strip():
                continue
            try:
                value = json.loads(line)
            except json.JSONDecodeError as exc:
                raise ValueError(f"Invalid JSON in {file_path}, line {line_number}: {exc}") from exc
            if not isinstance(value, dict):
                raise ValueError(f"Expected a JSON object in {file_path}, line {line_number}.")
            yield value


def load_pages(path: str | Path) -> list[PageRecord]:
    pages: list[PageRecord] = []
    seen_urls: set[str] = set()
    for line_number, raw in enumerate(iter_jsonl(path), start=1):
        try:
            page = PageRecord.model_validate(raw)
        except ValidationError as exc:
            raise ValueError(f"Invalid page record near JSONL record {line_number}: {exc}") from exc
        if page.url in seen_urls:
            logger.warning("Duplicate page URL ignored: %s", page.url)
            continue
        seen_urls.add(page.url)
        pages.append(page)
    return pages


def append_jsonl(path: str | Path, record: dict[str, Any]) -> None:
    file_path = Path(path)
    file_path.parent.mkdir(parents=True, exist_ok=True)
    with file_path.open("a", encoding="utf-8", newline="\n") as handle:
        handle.write(json.dumps(record, ensure_ascii=False, separators=(",", ":")))
        handle.write("\n")
        handle.flush()


def read_completed_ids(path: str | Path, key: str = "chunk_id") -> set[str]:
    file_path = Path(path)
    if not file_path.exists():
        return set()
    completed: set[str] = set()
    for row in iter_jsonl(file_path):
        value = row.get(key)
        if isinstance(value, str) and value:
            completed.add(value)
    return completed


def write_jsonl(path: str | Path, records: Iterable[dict[str, Any]]) -> int:
    file_path = Path(path)
    file_path.parent.mkdir(parents=True, exist_ok=True)
    count = 0
    with file_path.open("w", encoding="utf-8", newline="\n") as handle:
        for record in records:
            handle.write(json.dumps(record, ensure_ascii=False, separators=(",", ":")))
            handle.write("\n")
            count += 1
    return count
