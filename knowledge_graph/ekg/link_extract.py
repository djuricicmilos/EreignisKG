"""Offline link extraction: original HTML + crawl.db + source manifest.

Only exact crawler-normalized URLs and existing, unambiguous WebPage entities
are used. No mirror-host inference, no automatic work identity inference.
"""
from __future__ import annotations

import hashlib
import json
import re
import sqlite3
from collections import Counter, defaultdict
from pathlib import Path
from urllib.parse import urljoin, urlparse, urlunparse
from zipfile import ZipFile

from bs4 import BeautifulSoup

from .model import short_hash
from .textnorm import norm

VERIFICATION = "html:link"
METHOD = "det:link:"


def crawl_url(url):
    p = urlparse(url)
    if p.scheme not in {"http", "https"} or not p.netloc:
        return None
    host, scheme = p.netloc.lower(), p.scheme
    if host in {"beyng.com", "www.beyng.com"}:
        host, scheme = "www.beyng.com", "https"
    path = p.path or "/"
    if path.endswith("/index.html"):
        path = path[:-len("index.html")]
    return urlunparse((scheme, host, path, "", p.query, ""))


def page_number(url):
    m = re.search(r"\.(\d{1,4})\.html?$", urlparse(url).path)
    return int(m.group(1)) if m else None


def evidence_for(href, absolute, anchor, context, index, sha):
    # Keep a stable occurrence fingerprint even when readable context is truncated.
    digest = short_hash(href, absolute, anchor, context, index, sha)
    return norm(f"link:{digest} | href={href[:180]} | target={absolute[:180]} | anchor={anchor[:70]} | context={context[:100]}")[:600]


class RawLinks:
    def __init__(self, manifest, raw_zip, db):
        self.manifest = {r["url"]: r for r in json.loads(Path(manifest).read_text(encoding="utf-8"))}
        self.z = ZipFile(raw_zip)
        self.members = set(self.z.namelist())
        self.db = defaultdict(set)
        with sqlite3.connect(Path(db).resolve().as_uri() + "?mode=ro", uri=True) as con:
            for src, dst in con.execute("SELECT src,dst FROM links"):
                self.db[src].add(dst)
            self.db_urls = {r[0] for r in con.execute("SELECT url FROM pages")}
        self.verified = {}

    def close(self):
        self.z.close()

    def __enter__(self):
        return self

    def __exit__(self, *args):
        self.close()

    def read(self, url):
        r = self.manifest[url]
        if url not in self.db_urls:
            raise ValueError(f"URL missing from crawl.db: {url}")
        if r["format"] != "html":
            return []
        path = r["raw_path"].replace("\\", "/")
        matches = [p for p in (path, "raw/" + path) if p in self.members]
        if len(matches) != 1:
            raise ValueError(f"Expected exactly one RAW member: {path}")
        raw = self.z.read(matches[0])
        sha = hashlib.sha256(raw).hexdigest()
        if sha != r["sha256"]:
            raise ValueError(f"RAW hash mismatch: {url}")
        soup = BeautifulSoup(raw, "html.parser")
        base_tag = soup.find("base", href=True)
        base = urljoin(url, base_tag["href"]) if base_tag else url
        rows = []
        for i, a in enumerate(soup.find_all("a", href=True)):
            href = str(a["href"])
            absolute = urljoin(base, href.strip())
            dst = crawl_url(absolute)
            anchor = norm(a.get_text(" ", strip=True))
            parent = a.find_parent(["p", "li", "td", "div", "span", "footer", "nav"]) or a.parent
            # immediate container for bracket markers; paragraph for notes
            context = norm(parent.get_text(" ", strip=True)) if parent else anchor
            para = a.find_parent(["p", "li"])
            paragraph = norm(para.get_text(" ", strip=True)) if para else context
            rows.append(dict(src=url, dst=dst, href=href, absolute=absolute, anchor=anchor,
                             context=context, paragraph=paragraph, target=str(a.get("target", "")),
                             title=str(a.get("title", "")), nav=bool(a.find_parent(["nav", "header", "footer"])),
                             in_db=dst in self.db.get(url, set()),
                             evidence=evidence_for(href, absolute, anchor, context, i, sha)))
        return rows

    def verify(self, url, evidence):
        if url not in self.verified:
            self.verified[url] = {r["evidence"] for r in self.read(url) if r["in_db"]}
        return evidence in self.verified[url]


def classify(row, src, dst, pubs, translations):
    """Return predicate or audit category. Never infer a citation from a bare URL."""
    anchor = row["anchor"]
    low = anchor.casefold()
    if not row["dst"]:
        return "non_http"
    if row["src"] == row["dst"]:
        return "self_or_fragment"
    if low in {"reload", "refresh", "search", "home", "ereignis", "back to top"}:
        return "technical"
    if not row["in_db"]:
        return "not_in_crawl_links"
    if not src:
        return "source_not_in_graph"
    if not dst:
        return "mirror_review" if urlparse(row["dst"]).hostname in {"beyng.is", "www.beyng.is"} else "target_not_in_graph"
    if not anchor:
        return "empty_anchor"
    sp, dp = pubs.get(src), pubs.get(dst)
    sn, dn = page_number(row["src"]), page_number(row["dst"])
    if sp and sp == dp and sn is not None and dn is not None:
        if low in {"next", "next page", "nächste seite", "weiter"} and dn == sn + 1:
            return "ek:nextPage"
        if low in {"previous", "previous page", "vorherige seite", "zurück"} and dn == sn - 1:
            return "ek:previousPage"
    if sp and dp and sp != dp and dn is not None:
        known_pair = (sp, dp) in translations or (dp, sp) in translations
        # Explicit page marker with source-edition metadata, not a bare numeric link.
        bracket = bool(re.fullmatch(r"\[\s*" + re.escape(anchor) + r"\s*\]", row["context"]))
        ga_marker = bool(re.search(r"\{\s*" + re.escape(anchor) + r"\s*\}", row["paragraph"]))
        ga_anchor = re.fullmatch(r"GA\s+[\d/.-]+\s*:\s*(\d+)", anchor, re.I)
        if known_pair and ((bracket and anchor.isdigit() and int(anchor) == dn and row["target"].lower() == "_de" and row["title"])
                           or (ga_marker and ga_anchor and int(ga_anchor[1]) == dn)):
            return "ek:correspondsTo"
        # Numbered note + explicit citation cues; not navigation, not parallel marker.
        note = re.match(r"^\d{1,3}[.)]\s+", row["paragraph"])
        cue = re.search(r"\b(?:ibid\.?|ebd\.?|cf\.?|vgl\.?|see|Heidegger|original)\b", row["paragraph"], re.I)
        if not row["nav"] and note and cue and anchor.isdigit() and int(anchor) == dn and not (bracket or ga_marker):
            return "ek:citesPage"
    if sp and dp and sp != dp and not row["nav"] and re.search(r"\b(?:section|§)\s*\d+", anchor, re.I) and urlparse(row["absolute"]).fragment and re.search(r"\bsection\s+\d+", anchor, re.I):
        return "ek:citesPage"
    if re.search(r"\.ToC\.html?$", row["src"], re.I):
        return "toc_review"
    if row["nav"]:
        return "navigation_review"
    return "ek:linksTo"


def extract_links(store, raw_links, audit_path):
    by_url = {}
    for eid, e in store.entities.items():
        if e["type"] == "WebPage" and len(e["sources"]) == 1:
            by_url[e["sources"][0]] = eid
    pub_sets = defaultdict(set)
    translations = set()
    for f in store.facts.values():
        if f["predicate"] == "ek:pageOf":
            pub_sets[f["subject"]].add(f["object"])
        elif f["predicate"] == "ek:translationOf":
            translations.add((f["subject"], f["object"]))
    pubs = {k: next(iter(v)) for k,v in pub_sets.items() if len(v) == 1}
    counts, new, errors = Counter(), Counter(), []
    audit_path = Path(audit_path)
    audit_path.parent.mkdir(parents=True, exist_ok=True)
    def emit(s, p, o, row, kind):
        fid = "f_" + short_hash(s, p, o, False, None, None)
        if fid not in store.facts:
            new[p] += 1
        store.fact(s, p, o, url=row["src"], evidence=row["evidence"], verification=VERIFICATION, method=METHOD + kind)
    with audit_path.open("w", encoding="utf-8") as fh:
        for url, rec in raw_links.manifest.items():
            if rec["format"] != "html":
                continue
            try:
                rows = raw_links.read(url)
            except Exception as exc:
                errors.append({"url": url, "error": str(exc)})
                continue
            counts["html_documents"] += 1
            for row in rows:
                src, dst = by_url.get(url), by_url.get(row["dst"])
                kind = classify(row, src, dst, pubs, translations)
                counts[kind] += 1
                if kind.startswith("ek:"):
                    emit(src, kind, dst, row, kind[3:])
                    if kind == "ek:citesPage" and dst in pubs:
                        emit(src, "ek:cites", pubs[dst], row, "citesPage")
                fh.write(json.dumps({**row, "classification": kind}, ensure_ascii=False) + "\n")
    return {"counts": dict(counts), "new_facts": dict(new), "errors": errors}
