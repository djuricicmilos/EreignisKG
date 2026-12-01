from __future__ import annotations

import asyncio
import hashlib
import json
import logging
import os
import random
import re
import time
import unicodedata
from collections import Counter
from dataclasses import dataclass
from difflib import SequenceMatcher
from functools import lru_cache
from pathlib import Path
from typing import Any, Iterator

from openai import (
    APIConnectionError,
    APIStatusError,
    AsyncOpenAI,
    AuthenticationError,
    InternalServerError,
    NotFoundError,
    PermissionDeniedError,
    RateLimitError,
)
from pydantic import ValidationError

from .chunking import Chunk
from .io_utils import append_jsonl
from .models import ChunkExtraction, ExtractedEntity
from .prompts import SYSTEM_PROMPT, make_user_prompt

logger = logging.getLogger(__name__)

DEFAULT_FUZZY_THRESHOLD = 0.9
_DEFAULT_OUTPUT_TOKEN_ESTIMATE = 1024


# --------------------------------------------------------------------------
# Text normalization and grounding
# --------------------------------------------------------------------------

_INVISIBLE_CHARS = "­​‌‍⁠﻿"
_INVISIBLE_RE = re.compile(f"[{_INVISIBLE_CHARS}]")
# Invisible characters count as part of a word so that "Da­sein" stays one token.
_WORD_RE = re.compile(rf"(?:\w|[{_INVISIBLE_CHARS}])+")
_WHITESPACE_RE = re.compile(r"\s+")
_PUNCTUATION_MAP = str.maketrans(
    {
        "‘": "'", "’": "'", "‚": "'", "‛": "'",
        "‹": "'", "›": "'", "´": "'", "`": "'",
        "“": '"', "”": '"', "„": '"', "‟": '"',
        "«": '"', "»": '"',
        "‐": "-", "‑": "-", "‒": "-", "–": "-",
        "—": "-", "―": "-", "−": "-",
    }
)


def _canonical_text(value: str) -> str:
    """Unify quotes and dashes, apply NFKC, drop invisible characters, collapse whitespace. Keeps case."""
    value = unicodedata.normalize("NFKC", value.translate(_PUNCTUATION_MAP))
    value = _INVISIBLE_RE.sub("", value)
    return _WHITESPACE_RE.sub(" ", value).strip()


def _normalized_text(value: str) -> str:
    return _canonical_text(value).casefold()


def entity_key(name: str) -> str:
    """Identity key for an entity name, also meant for MERGE in the Neo4j loader.

    Case-sensitive on purpose: in English Heidegger translations "Being" (Sein)
    and "being" (Seiendes) are different concepts, and German nouns differ from
    verbs by case ("Sein" / "sein").
    """
    return _canonical_text(name).strip(" \"'")


def _word_tokens(text: str) -> tuple[list[str], list[tuple[int, int]]]:
    tokens: list[str] = []
    spans: list[tuple[int, int]] = []
    for match in _WORD_RE.finditer(text):
        token = _normalized_text(match.group())
        if token:
            tokens.append(token)
            spans.append(match.span())
    return tokens, spans


@dataclass(frozen=True)
class _SourceIndex:
    text: str
    normalized: str
    tokens: list[str]
    spans: list[tuple[int, int]]
    counts: Counter[str]

    @classmethod
    def build(cls, text: str) -> _SourceIndex:
        tokens, spans = _word_tokens(text)
        return cls(text, _normalized_text(text), tokens, spans, Counter(tokens))


@dataclass(frozen=True)
class GroundingMatch:
    """How an evidence string was found in the source.

    method "exact": the normalized evidence is a substring of the normalized source.
    method "aligned": the evidence words occur in order in a short source window
    (differences in punctuation, markup or a few words); evidence is then replaced
    by the verbatim source span, so stored evidence is always a real quotation.
    score: share of evidence words found in order (1.0 for exact matches).
    """

    method: str
    score: float
    evidence: str


def _ground(evidence: str, source: _SourceIndex, threshold: float) -> GroundingMatch | None:
    normalized = _normalized_text(evidence)
    if not normalized:
        return None
    if normalized in source.normalized:
        return GroundingMatch("exact", 1.0, evidence)

    evidence_tokens, _ = _word_tokens(evidence)
    if not evidence_tokens or not source.tokens:
        return None
    size = len(evidence_tokens)
    # Cheap upper bound before alignment: how many evidence words exist in the source at all.
    available = sum(min(count, source.counts[token]) for token, count in Counter(evidence_tokens).items())
    if available / size < threshold:
        return None

    window = size + max(2, size // 5)
    evidence_vocabulary = set(evidence_tokens)
    matcher = SequenceMatcher(None, autojunk=False)
    matcher.set_seq2(evidence_tokens)
    best_score = 0.0
    best_span: tuple[int, int] | None = None
    for start, token in enumerate(source.tokens):
        if token not in evidence_vocabulary:
            continue
        candidate = source.tokens[start : start + window]
        matcher.set_seq1(candidate)
        # quick_ratio() bounds the number of matching words from above; skip windows that cannot win.
        if matcher.quick_ratio() * (len(candidate) + size) / 2 <= max(best_score, threshold - 1e-9) * size:
            continue
        blocks = [block for block in matcher.get_matching_blocks() if block.size]
        score = sum(block.size for block in blocks) / size
        if score > best_score:
            best_score = score
            best_span = (start + blocks[0].a, start + blocks[-1].a + blocks[-1].size - 1)
            if score == 1.0:
                break
    if best_span is None or best_score < threshold:
        return None
    begin = source.spans[best_span[0]][0]
    end = source.spans[best_span[1]][1]
    return GroundingMatch("aligned", round(best_score, 3), source.text[begin:end])


@dataclass(frozen=True)
class GroundingResult:
    extraction: ChunkExtraction
    entity_matches: list[GroundingMatch]
    relation_matches: list[GroundingMatch]
    stats: dict[str, int]


def ground_extraction(
    extraction: ChunkExtraction,
    source_text: str,
    *,
    fuzzy_threshold: float = DEFAULT_FUZZY_THRESHOLD,
) -> GroundingResult:
    """Apply the rules that JSON Schema cannot express: grounded evidence, unique
    entity names, relations only between kept entities, no self-loops."""
    source = _SourceIndex.build(source_text)
    stats: Counter[str] = Counter()

    entities: list[ExtractedEntity] = []
    entity_matches: list[GroundingMatch] = []
    by_key: dict[str, ExtractedEntity] = {}
    for entity in extraction.entities:
        key = entity_key(entity.name)
        if not key:
            stats["entities_dropped_empty_name"] += 1
            continue
        if key in by_key:
            stats["entities_dropped_duplicate"] += 1
            continue
        match = _ground(entity.evidence, source, fuzzy_threshold)
        if match is None:
            stats["entities_dropped_ungrounded"] += 1
            logger.debug("Dropping entity without evidence in the source: %r", entity.name)
            continue
        if match.method == "aligned":
            stats["entities_realigned"] += 1
            entity = entity.model_copy(update={"evidence": match.evidence})
        by_key[key] = entity
        entities.append(entity)
        entity_matches.append(match)

    # Relations point to entities by name. An exact key wins; a case-insensitive
    # match is used only when it is unambiguous ("being" vs "Being" stays apart).
    by_folded_key: dict[str, list[ExtractedEntity]] = {}
    for key, entity in by_key.items():
        by_folded_key.setdefault(key.casefold(), []).append(entity)

    def resolve(name: str) -> ExtractedEntity | None:
        key = entity_key(name)
        if key in by_key:
            return by_key[key]
        candidates = by_folded_key.get(key.casefold(), [])
        return candidates[0] if len(candidates) == 1 else None

    relations = []
    relation_matches: list[GroundingMatch] = []
    seen_relations: set[tuple[str, Any, str, str]] = set()
    for relation in extraction.relations:
        source_entity = resolve(relation.source_entity)
        target_entity = resolve(relation.target_entity)
        if source_entity is None or target_entity is None:
            stats["relations_dropped_unknown_entity"] += 1
            continue
        if source_entity is target_entity:
            stats["relations_dropped_self_loop"] += 1
            continue
        match = _ground(relation.evidence, source, fuzzy_threshold)
        if match is None:
            stats["relations_dropped_ungrounded"] += 1
            logger.debug(
                "Dropping relation without evidence in the source: %s -[%s]-> %s",
                relation.source_entity,
                relation.predicate,
                relation.target_entity,
            )
            continue
        relation_key = (
            entity_key(source_entity.name),
            relation.predicate,
            entity_key(target_entity.name),
            _normalized_text(match.evidence),
        )
        if relation_key in seen_relations:
            stats["relations_dropped_duplicate"] += 1
            continue
        seen_relations.add(relation_key)

        updates: dict[str, Any] = {}
        if relation.source_entity != source_entity.name:
            updates["source_entity"] = source_entity.name
        if relation.target_entity != target_entity.name:
            updates["target_entity"] = target_entity.name
        if match.method == "aligned":
            stats["relations_realigned"] += 1
            updates["evidence"] = match.evidence
        if updates:
            relation = relation.model_copy(update=updates)
        relations.append(relation)
        relation_matches.append(match)

    stats["entities_kept"] = len(entities)
    stats["relations_kept"] = len(relations)
    grounded = extraction.model_copy(update={"entities": entities, "relations": relations})
    return GroundingResult(grounded, entity_matches, relation_matches, dict(stats))


def validate_grounding(
    extraction: ChunkExtraction,
    source_text: str,
    *,
    fuzzy_threshold: float = DEFAULT_FUZZY_THRESHOLD,
) -> ChunkExtraction:
    """Backwards-compatible wrapper around ground_extraction."""
    return ground_extraction(extraction, source_text, fuzzy_threshold=fuzzy_threshold).extraction


def _grounding_source(chunk: Chunk) -> str:
    return chunk.text


# --------------------------------------------------------------------------
# Errors, retries and rate limiting
# --------------------------------------------------------------------------


class ExtractionError(RuntimeError):
    """This chunk could not be extracted; other chunks may still succeed."""


class FatalExtractionError(RuntimeError):
    """Configuration or account problem: every further request would fail as well."""

    summary: dict[str, int] | None = None


class _InvalidModelOutput(Exception):
    """A response arrived but is unusable; a new sample may be valid."""


_TRANSIENT_STATUS_CODES = {408, 409}
_FATAL_ERROR_CODES = {"insufficient_quota", "invalid_api_key", "model_not_found"}


def _classify_api_error(exc: Exception) -> str:
    """Return "transient" (retry), "fatal" (stop the run) or "permanent" (give up on this chunk)."""
    if isinstance(exc, APIConnectionError):  # includes APITimeoutError
        return "transient"
    if isinstance(exc, APIStatusError):
        codes = {getattr(exc, "code", None), getattr(exc, "type", None)}
        if codes & _FATAL_ERROR_CODES:
            return "fatal"
        if isinstance(exc, (AuthenticationError, PermissionDeniedError, NotFoundError)):
            return "fatal"
        if isinstance(exc, (RateLimitError, InternalServerError)):
            return "transient"
        if exc.status_code in _TRANSIENT_STATUS_CODES:
            return "transient"
    return "permanent"


def _retry_after_seconds(exc: Exception) -> float | None:
    headers = getattr(getattr(exc, "response", None), "headers", None)
    if not headers:
        return None
    for name, scale in (("retry-after-ms", 0.001), ("retry-after", 1.0)):
        value = headers.get(name)
        if value is None:
            continue
        try:
            seconds = float(value) * scale
        except ValueError:  # HTTP-date form; fall back to exponential backoff
            continue
        if 0 <= seconds <= 300:
            return seconds
    return None


def _backoff_delay(failures: int) -> float:
    return min(30.0, 1.5 * 2 ** (failures - 1)) + random.uniform(0.0, 0.5)


class AsyncRateLimiter:
    """Token buckets for requests and tokens per minute, plus a cooldown shared by all workers.

    Concurrency alone does not respect provider limits: three slow requests and
    three fast ones use very different shares of RPM and TPM. Without RPM/TPM
    settings the limiter only enforces the shared cooldown after a 429.
    """

    def __init__(
        self,
        requests_per_minute: float | None = None,
        tokens_per_minute: float | None = None,
    ) -> None:
        for name, value in (("requests_per_minute", requests_per_minute), ("tokens_per_minute", tokens_per_minute)):
            if value is not None and value <= 0:
                raise ValueError(f"{name} must be positive")
        self._rpm = requests_per_minute
        self._tpm = tokens_per_minute
        self._request_budget = float(requests_per_minute or 0)
        self._token_budget = float(tokens_per_minute or 0)
        self._refilled_at = time.monotonic()
        self._cooldown_until = 0.0
        self._lock = asyncio.Lock()

    @property
    def limits_tokens(self) -> bool:
        return self._tpm is not None

    def cooldown(self, seconds: float) -> None:
        self._cooldown_until = max(self._cooldown_until, time.monotonic() + seconds)

    def _refill(self, now: float) -> None:
        elapsed = now - self._refilled_at
        self._refilled_at = now
        if self._rpm:
            self._request_budget = min(self._rpm, self._request_budget + elapsed * self._rpm / 60)
        if self._tpm:
            self._token_budget = min(self._tpm, self._token_budget + elapsed * self._tpm / 60)

    async def acquire(self, tokens: int = 0) -> None:
        if self._tpm:
            tokens = min(tokens, int(self._tpm))
        while True:
            async with self._lock:
                now = time.monotonic()
                self._refill(now)
                wait = self._cooldown_until - now
                if wait <= 0:
                    waits = []
                    if self._rpm and self._request_budget < 1:
                        waits.append((1 - self._request_budget) * 60 / self._rpm)
                    if self._tpm and self._token_budget < tokens:
                        waits.append((tokens - self._token_budget) * 60 / self._tpm)
                    if not waits:
                        if self._rpm:
                            self._request_budget -= 1
                        if self._tpm:
                            self._token_budget -= tokens
                        return
                    wait = max(waits)
            await asyncio.sleep(wait)


@lru_cache(maxsize=4)
def _get_encoding(name: str) -> Any:
    import tiktoken

    return tiktoken.get_encoding(name)


def request_fingerprint(request: dict[str, Any]) -> str:
    """Hash of everything that determines the model's answer: model, prompts, chunk, schema, limits."""
    payload = json.dumps(request, sort_keys=True, ensure_ascii=False, separators=(",", ":"))
    return hashlib.sha256(payload.encode("utf-8")).hexdigest()


# --------------------------------------------------------------------------
# Extractor
# --------------------------------------------------------------------------


@dataclass(frozen=True)
class ExtractionResult:
    raw: ChunkExtraction
    grounding: GroundingResult
    usage: dict[str, Any]
    request_fingerprint: str

    @property
    def extraction(self) -> ChunkExtraction:
        return self.grounding.extraction


class StructuredLLMExtractor:
    def __init__(
        self,
        *,
        api_key: str,
        model: str,
        base_url: str | None = None,
        response_format: str = "json_schema",
        timeout_seconds: float = 120,
        max_retries: int = 5,
        max_invalid_output_retries: int = 2,
        max_output_tokens: int | None = None,
        fuzzy_threshold: float = DEFAULT_FUZZY_THRESHOLD,
        rate_limiter: AsyncRateLimiter | None = None,
        token_encoding: str = "cl100k_base",
    ) -> None:
        if not api_key:
            raise ValueError("OPENAI_API_KEY is missing. Put the provider key in your .env file.")
        if response_format not in {"json_schema", "json_object"}:
            raise ValueError("LLM_RESPONSE_FORMAT must be json_schema or json_object")
        if not 0 < fuzzy_threshold <= 1:
            raise ValueError("fuzzy_threshold must be in (0, 1]")
        self.model = model
        self.response_format = response_format
        self.max_retries = max_retries
        self.max_invalid_output_retries = max_invalid_output_retries
        self.max_output_tokens = max_output_tokens
        self.fuzzy_threshold = fuzzy_threshold
        self.rate_limiter = rate_limiter or AsyncRateLimiter()
        self.token_encoding = token_encoding

        schema = ChunkExtraction.model_json_schema()
        if response_format == "json_schema":
            self._system_prompt = SYSTEM_PROMPT
            self._response_format: dict[str, Any] = {
                "type": "json_schema",
                "json_schema": {
                    "name": "chunk_entity_relation_extraction",
                    "strict": True,
                    "schema": schema,
                },
            }
        else:
            # In json_object mode the model never sees the schema unless the prompt contains it.
            self._system_prompt = (
                f"{SYSTEM_PROMPT}\n\nReturn only a JSON object that conforms to this JSON Schema:\n"
                f"{json.dumps(schema, ensure_ascii=False)}"
            )
            self._response_format = {"type": "json_object"}

        self.client = AsyncOpenAI(
            api_key=api_key,
            base_url=base_url or None,
            timeout=timeout_seconds,
            max_retries=0,  # retries are handled here, with error classification
        )

    def build_request(self, chunk: Chunk) -> dict[str, Any]:
        user_prompt = make_user_prompt(
            title=chunk.page_title,
            url=chunk.page_url,
            headings=chunk.headings,
            text=chunk.text,
        )
        request: dict[str, Any] = {
            "model": self.model,
            "messages": [
                {"role": "system", "content": self._system_prompt},
                {"role": "user", "content": user_prompt},
            ],
            "response_format": self._response_format,
        }
        if self.max_output_tokens is not None:
            request["max_completion_tokens"] = self.max_output_tokens
        return request

    def fingerprint(self, chunk: Chunk) -> str:
        return request_fingerprint(self.build_request(chunk))

    def _estimate_tokens(self, request: dict[str, Any]) -> int:
        encoding = _get_encoding(self.token_encoding)
        prompt_tokens = sum(
            len(encoding.encode(message["content"], disallowed_special=())) + 4
            for message in request["messages"]
        )
        return prompt_tokens + (self.max_output_tokens or _DEFAULT_OUTPUT_TOKEN_ESTIMATE)

    @staticmethod
    def _parse(response: Any) -> ChunkExtraction:
        if not response.choices:
            raise _InvalidModelOutput("response contains no choices")
        choice = response.choices[0]
        message = choice.message
        finish_reason = choice.finish_reason
        refusal = getattr(message, "refusal", None)
        if refusal:
            raise ExtractionError(f"model refused the chunk: {refusal}")
        if finish_reason == "length":
            # Repeating the same request would be truncated again.
            raise ExtractionError(
                "output was truncated (finish_reason=length); "
                "raise LLM_MAX_OUTPUT_TOKENS or lower CHUNK_MAX_TOKENS"
            )
        if finish_reason == "content_filter":
            raise ExtractionError("output was blocked by the provider's content filter")
        if not message.content:
            raise _InvalidModelOutput(f"empty content (finish_reason={finish_reason})")
        try:
            return ChunkExtraction.model_validate_json(message.content)
        except ValidationError as exc:
            raise _InvalidModelOutput(f"output failed schema validation: {str(exc)[:500]}") from exc

    async def extract(self, chunk: Chunk) -> ExtractionResult:
        request = self.build_request(chunk)
        estimated_tokens = self._estimate_tokens(request) if self.rate_limiter.limits_tokens else 0
        attempts = transient_failures = invalid_outputs = 0
        while True:
            attempts += 1
            await self.rate_limiter.acquire(estimated_tokens)
            try:
                response = await self.client.chat.completions.create(**request)
                parsed = self._parse(response)
            except ExtractionError:
                raise
            except _InvalidModelOutput as exc:
                invalid_outputs += 1
                if invalid_outputs > self.max_invalid_output_retries:
                    raise ExtractionError(f"unusable model output after {invalid_outputs} attempts: {exc}") from exc
                logger.warning("Chunk %s: %s; sampling again", chunk.chunk_id, exc)
                continue
            except Exception as exc:
                kind = _classify_api_error(exc)
                if kind == "fatal":
                    raise FatalExtractionError(f"{type(exc).__name__}: {exc}") from exc
                if kind == "permanent":
                    raise ExtractionError(f"{type(exc).__name__}: {exc}") from exc
                transient_failures += 1
                if transient_failures > self.max_retries:
                    raise ExtractionError(
                        f"gave up after {transient_failures} transient errors; last: {type(exc).__name__}: {exc}"
                    ) from exc
                retry_after = _retry_after_seconds(exc)
                delay = retry_after if retry_after is not None else _backoff_delay(transient_failures)
                logger.warning(
                    "Chunk %s: transient error %d/%d (%s); retrying in %.1fs",
                    chunk.chunk_id,
                    transient_failures,
                    self.max_retries,
                    type(exc).__name__,
                    delay,
                )
                if isinstance(exc, RateLimitError):
                    # The quota is shared, so every worker pauses, not only this one.
                    self.rate_limiter.cooldown(delay)
                else:
                    await asyncio.sleep(delay)
                continue

            grounding = ground_extraction(parsed, _grounding_source(chunk), fuzzy_threshold=self.fuzzy_threshold)
            usage_info = getattr(response, "usage", None)
            usage = {
                "prompt_tokens": getattr(usage_info, "prompt_tokens", None),
                "completion_tokens": getattr(usage_info, "completion_tokens", None),
                "total_tokens": getattr(usage_info, "total_tokens", None),
                "finish_reason": response.choices[0].finish_reason,
                "model": getattr(response, "model", None),
                "attempts": attempts,
            }
            return ExtractionResult(parsed, grounding, usage, request_fingerprint(request))

    async def close(self) -> None:
        await self.client.close()


# --------------------------------------------------------------------------
# Checkpoint (JSONL output)
# --------------------------------------------------------------------------

def load_chunks(path: str | Path) -> list[Chunk]:
    chunks: list[Chunk] = []

    with Path(path).open("r", encoding="utf-8") as handle:
        for line_number, line in enumerate(handle, 1):
            if not line.strip():
                continue

            try:
                record = json.loads(line)
                chunks.append(Chunk(**record))
            except (json.JSONDecodeError, TypeError, KeyError) as exc:
                raise ValueError(
                    f"Invalid chunk at line {line_number} in {path}: {exc}"
                ) from exc

    return chunks

def _text_hash(text: str | None) -> str:
    return hashlib.sha256((text or "").encode("utf-8")).hexdigest()


def _iter_jsonl(path: Path) -> Iterator[tuple[int, dict[str, Any]]]:
    if not path.exists():
        return
    malformed = 0
    with path.open("r", encoding="utf-8") as handle:
        for line_number, line in enumerate(handle, 1):
            if not line.strip():
                continue
            try:
                record = json.loads(line)
            except json.JSONDecodeError:
                malformed += 1
                continue
            if isinstance(record, dict) and "chunk_id" in record:
                yield line_number, record
            else:
                malformed += 1
    if malformed:
        logger.warning("Skipped %d malformed lines in %s", malformed, path)


def _repair_unterminated_last_line(path: Path) -> None:
    """A crash during a write can leave half a record without a newline. The next
    append would glue a new record onto it, so the fragment is removed first."""
    if not path.exists() or path.stat().st_size == 0:
        return
    with path.open("rb+") as handle:
        end = handle.seek(0, os.SEEK_END)
        handle.seek(end - 1)
        if handle.read(1) == b"\n":
            return
        cut, position = 0, end
        while position > 0:
            step = min(65536, position)
            position -= step
            handle.seek(position)
            index = handle.read(step).rfind(b"\n")
            if index != -1:
                cut = position + index + 1
                break
        handle.seek(cut)
        tail = handle.read()
        try:
            json.loads(tail)
        except (json.JSONDecodeError, UnicodeDecodeError):
            logger.warning("Removing an unfinished last record (%d bytes) from %s", end - cut, path)
            handle.truncate(cut)
        else:
            handle.seek(end)
            handle.write(b"\n")


@dataclass(frozen=True)
class _CheckpointEntry:
    fingerprint: str | None
    text_hash: str | None


def _load_checkpoint(path: Path) -> dict[str, _CheckpointEntry]:
    entries: dict[str, _CheckpointEntry] = {}
    for _, record in _iter_jsonl(path):
        fingerprint = record.get("request_fingerprint")
        # Records written before fingerprints existed are matched by their text.
        text_hash = None if fingerprint else _text_hash(record.get("text"))
        entries[str(record["chunk_id"])] = _CheckpointEntry(fingerprint, text_hash)
    return entries


def iter_latest_records(path: str | Path) -> Iterator[dict[str, Any]]:
    """Yield one record per chunk_id, the most recent one.

    A re-extracted chunk appends a newer record instead of rewriting the file,
    so the Neo4j loader should read the output through this function.
    """
    path = Path(path)
    last_line: dict[str, int] = {}
    for line_number, record in _iter_jsonl(path):
        last_line[str(record["chunk_id"])] = line_number
    keep = set(last_line.values())
    for line_number, record in _iter_jsonl(path):
        if line_number in keep:
            yield record


def _drop_duplicate_chunks(chunks: list[Chunk]) -> list[Chunk]:
    seen: dict[str, str] = {}
    unique: list[Chunk] = []
    duplicates = 0
    for chunk in chunks:
        chunk_id = str(chunk.chunk_id)
        digest = _text_hash(chunk.text)
        previous = seen.get(chunk_id)
        if previous is None:
            seen[chunk_id] = digest
            unique.append(chunk)
        elif previous == digest:
            duplicates += 1
        else:
            raise ValueError(
                f"chunk_id {chunk_id!r} belongs to two different texts. Checkpointing needs "
                "unique, stable ids; check how chunking.py builds chunk_id."
            )
    if duplicates:
        logger.warning("Skipped %d chunks that repeat an earlier chunk_id with the same text", duplicates)
    return unique


def _make_record(chunk: Chunk, result: ExtractionResult) -> dict[str, Any]:
    return {
        "chunk_id": chunk.chunk_id,
        "page_url": chunk.page_url,
        "page_title": chunk.page_title,
        "page_type": chunk.page_type,
        "headings": chunk.headings,
        "chunk_index": chunk.chunk_index,
        "token_count": chunk.token_count,
        "text": chunk.text,
        "entities": [item.model_dump(mode="json") for item in result.extraction.entities],
        "relations": [item.model_dump(mode="json") for item in result.extraction.relations],
        # Parallel to entities/relations; kept outside the items so the models stay unchanged.
        "entity_grounding": [{"method": m.method, "score": m.score} for m in result.grounding.entity_matches],
        "relation_grounding": [{"method": m.method, "score": m.score} for m in result.grounding.relation_matches],
        "grounding_stats": result.grounding.stats,
        # Unfiltered model output, so grounding can be re-tuned later without new API calls.
        "raw_extraction": result.raw.model_dump(mode="json"),
        "request_fingerprint": result.request_fingerprint,
        "usage": result.usage,
    }


# --------------------------------------------------------------------------
# Run
# --------------------------------------------------------------------------


async def extract_all(
    *,
    chunks_path: str | Path,
    output_path: str | Path,
    api_key: str,
    model: str,
    base_url: str | None = None,
    response_format: str = "json_schema",
    max_tokens: int = 700,
    overlap_tokens: int = 100,
    encoding_name: str = "cl100k_base",
    concurrency: int = 3,
    timeout_seconds: float = 120,
    max_retries: int = 5,
    max_invalid_output_retries: int = 2,
    max_output_tokens: int | None = None,
    requests_per_minute: float | None = None,
    tokens_per_minute: float | None = None,
    fuzzy_threshold: float = DEFAULT_FUZZY_THRESHOLD,
    max_consecutive_failures: int = 20,
    reextract_stale: bool = False,
    limit_chunks: int | None = None,
) -> dict[str, int]:
    if concurrency < 1:
        raise ValueError("concurrency must be >= 1")
    if max_consecutive_failures < 1:
        raise ValueError("max_consecutive_failures must be >= 1")

    chunks = load_chunks(chunks_path)
    chunks = _drop_duplicate_chunks(chunks)
    if limit_chunks is not None:
        chunks = chunks[:limit_chunks]

    output = Path(output_path)
    _repair_unterminated_last_line(output)
    checkpoint = _load_checkpoint(output)

    extractor = StructuredLLMExtractor(
        api_key=api_key,
        model=model,
        base_url=base_url,
        response_format=response_format,
        timeout_seconds=timeout_seconds,
        max_retries=max_retries,
        max_invalid_output_retries=max_invalid_output_retries,
        max_output_tokens=max_output_tokens,
        fuzzy_threshold=fuzzy_threshold,
        rate_limiter=AsyncRateLimiter(requests_per_minute, tokens_per_minute),
        token_encoding=encoding_name,
    )
    try:
        pending: list[Chunk] = []
        completed = stale = 0
        for chunk in chunks:
            entry = checkpoint.get(str(chunk.chunk_id))
            if entry is None:
                pending.append(chunk)
                continue
            if entry.fingerprint is not None:
                done = entry.fingerprint == extractor.fingerprint(chunk)
            else:
                done = entry.text_hash == _text_hash(chunk.text)
            if done:
                completed += 1
            else:
                stale += 1
                pending.append(chunk)

        if stale and not reextract_stale:
            raise ValueError(
                f"{stale} chunks already have records made from a different text, prompt, schema or model. "
                "Use a new output file, or set LLM_REEXTRACT_STALE=1 to extract them again "
                "(the newer record then takes precedence in iter_latest_records)."
            )
        logger.info(
            "chunks: %d | completed: %d | stale: %d | pending: %d",
            len(chunks),
            completed,
            stale,
            len(pending),
        )

        counters: Counter[str] = Counter()
        consecutive_failures = 0
        fatal_errors: list[FatalExtractionError] = []
        stop = asyncio.Event()
        write_lock = asyncio.Lock()
        pending_iter = iter(pending)

        def handle_failure(chunk: Chunk, exc: Exception) -> None:
            nonlocal consecutive_failures
            counters["chunks_failed"] += 1
            if isinstance(exc, FatalExtractionError):
                logger.error("Stopping the run: %s", exc)
                fatal_errors.append(exc)
                stop.set()
                return
            consecutive_failures += 1
            logger.error("Chunk %s failed and was not checkpointed: %s", chunk.chunk_id, exc, exc_info=exc)
            if consecutive_failures >= max_consecutive_failures and not stop.is_set():
                fatal_errors.append(
                    FatalExtractionError(
                        f"{consecutive_failures} chunks failed in a row, which points to a configuration "
                        "problem rather than bad chunks; the last error is logged above"
                    )
                )
                stop.set()

        async def process(chunk: Chunk) -> None:
            nonlocal consecutive_failures
            try:
                result = await extractor.extract(chunk)
            except Exception as exc:
                handle_failure(chunk, exc)
                return
            consecutive_failures = 0
            record = _make_record(chunk, result)
            async with write_lock:
                await asyncio.to_thread(append_jsonl, output, record)
            counters["chunks_processed"] += 1
            counters.update(result.grounding.stats)
            logger.info(
                "Processed %d/%d: %s | entities=%d (dropped %d) relations=%d (dropped %d)",
                counters["chunks_processed"] + counters["chunks_failed"],
                len(pending),
                chunk.chunk_id,
                len(result.extraction.entities),
                len(result.raw.entities) - len(result.extraction.entities),
                len(result.extraction.relations),
                len(result.raw.relations) - len(result.extraction.relations),
            )

        async def worker() -> None:
            # A fixed pool pulls chunks one by one: no task per chunk is created up front,
            # and unlike fixed batches no worker waits for the slowest chunk of a batch.
            while not stop.is_set():
                chunk = next(pending_iter, None)
                if chunk is None:
                    return
                await process(chunk)

        await asyncio.gather(*(worker() for _ in range(min(concurrency, max(1, len(pending))))))
    finally:
        await extractor.close()

    summary = {
        "chunks_loaded": len(chunks),
        "chunks_total": len(chunks),
        "chunks_previously_completed": completed,
        "chunks_stale": stale,
        "chunks_processed": counters["chunks_processed"],
        "chunks_failed": counters["chunks_failed"],
        "chunks_not_attempted": len(pending) - counters["chunks_processed"] - counters["chunks_failed"],
        **{key: value for key, value in sorted(counters.items()) if key.startswith(("entities_", "relations_"))},
    }
    logger.info("Extraction summary: %s", summary)
    if fatal_errors:
        error = fatal_errors[0]
        error.summary = summary
        raise error
    return summary


def _env_str(name: str) -> str:
    return os.getenv(name, "").strip()


def _env_optional_int(name: str) -> int | None:
    value = _env_str(name)
    return int(value) if value else None


def _env_optional_float(name: str) -> float | None:
    value = _env_str(name)
    return float(value) if value else None


def _env_bool(name: str) -> bool:
    return _env_str(name).lower() in {"1", "true", "yes", "on"}


def run_extraction_from_env(
    *,
    chunks_path: str | Path,
    output_path: str | Path,
    limit_chunks: int | None = None,
) -> dict[str, int]:
    return asyncio.run(
        extract_all(
            chunks_path=chunks_path,
            output_path=output_path,
            api_key=os.getenv("OPENAI_API_KEY", ""),
            model=os.getenv("LLM_MODEL", "gpt-4o-mini"),
            base_url=os.getenv("OPENAI_BASE_URL") or None,
            response_format=os.getenv("LLM_RESPONSE_FORMAT", "json_schema"),
            max_tokens=int(os.getenv("CHUNK_MAX_TOKENS", "700")),
            overlap_tokens=int(os.getenv("CHUNK_OVERLAP_TOKENS", "100")),
            encoding_name=os.getenv("TOKENIZER_ENCODING", "cl100k_base"),
            concurrency=int(os.getenv("LLM_CONCURRENCY", "3")),
            timeout_seconds=float(os.getenv("LLM_TIMEOUT_SECONDS", "120")),
            max_retries=int(os.getenv("LLM_MAX_RETRIES", "5")),
            max_invalid_output_retries=int(os.getenv("LLM_INVALID_OUTPUT_RETRIES", "2")),
            max_output_tokens=_env_optional_int("LLM_MAX_OUTPUT_TOKENS"),
            requests_per_minute=_env_optional_float("LLM_REQUESTS_PER_MINUTE"),
            tokens_per_minute=_env_optional_float("LLM_TOKENS_PER_MINUTE"),
            fuzzy_threshold=float(os.getenv("GROUNDING_FUZZY_THRESHOLD", str(DEFAULT_FUZZY_THRESHOLD))),
            max_consecutive_failures=int(os.getenv("LLM_MAX_CONSECUTIVE_FAILURES", "20")),
            reextract_stale=_env_bool("LLM_REEXTRACT_STALE"),
            limit_chunks=limit_chunks,
        )
    )