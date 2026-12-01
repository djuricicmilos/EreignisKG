from __future__ import annotations

import hashlib
import logging
from collections import Counter
from pathlib import Path
from urllib.parse import urljoin, urlsplit, urlunsplit

from bs4 import BeautifulSoup

from .io_utils import load_pages, write_jsonl
from .models import PageRecord

logger = logging.getLogger(__name__)


def canonicalize_url(raw_url: str) -> tuple[str, str] | None:
    """Return (fragment-free URL, fragment); reject non-HTTP(S) targets."""
    try:
        parsed = urlsplit(raw_url.strip())
    except ValueError:
        return None
    scheme = parsed.scheme.lower()
    if scheme not in {"http", "https"} or not parsed.netloc:
        return None
    hostname = (parsed.hostname or "").lower()
    if not hostname:
        return None
    try:
        port = parsed.port
    except ValueError:
        return None
    netloc = hostname
    if port and not ((scheme == "http" and port == 80) or (scheme == "https" and port == 443)):
        netloc = f"{hostname}:{port}"
    path = parsed.path or "/"
    normalized = urlunsplit((scheme, netloc, path, parsed.query, ""))
    return normalized, parsed.fragment


def _is_internal(url: str, base_domain: str) -> bool:
    hostname = (urlsplit(url).hostname or "").lower()
    domain = base_domain.lower().lstrip(".")
    return hostname == domain or hostname.endswith("." + domain)

def normalize_link_record(
    raw: dict[str, object], base_domain: str = "beyng.com", include_external: bool = False
) -> dict[str, object] | None:
    """Normalize a link exported by another crawler into this project's link schema."""
    source = str(raw.get("source_url") or raw.get("source") or "").strip()
    href = str(raw.get("href") or raw.get("target_url") or raw.get("url") or "").strip()
    if not source or not href:
        return None
    absolute = urljoin(source, href)
    canonical = canonicalize_url(absolute)
    source_canonical = canonicalize_url(source)
    if canonical is None or source_canonical is None:
        return None
    target_url, fragment = canonical
    if not include_external and not _is_internal(target_url, base_domain):
        return None
    anchor_text = str(raw.get("anchor_text") or raw.get("text") or "").strip()
    original_href = str(raw.get("href") or href)
    digest_src = "\x1f".join((source_canonical[0], target_url, fragment, anchor_text, original_href))
    return {
        "link_id": hashlib.sha256(digest_src.encode("utf-8")).hexdigest()[:24],
        "source_url": source_canonical[0],
        "target_url": target_url,
        "anchor_text": anchor_text,
        "fragment": fragment,
        "href": original_href,
        "occurrences": int(raw.get("occurrences") or 1),
    }
