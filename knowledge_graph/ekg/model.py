"""Model podataka za izvučene entitete i činjenice + jedinstveni ID-jevi + validacija.

Svaka činjenica je trojka (subjekat, predikat, objekat) sa listom dokaza.
Dokaz = {url, text, verification, method}. Ista trojka iz više izvora se spaja u JEDNU
činjenicu sa više dokaza (deduplikacija).
"""
from __future__ import annotations

import hashlib
import json
import re
import unicodedata
from collections import Counter, defaultdict
from urllib.parse import urlparse

from . import config
from .textnorm import norm

# ---------------------------------------------------------------------------
# Hijerarhija tipova (mora odgovarati ontologiji)
# ---------------------------------------------------------------------------
SUPERCLASS = {
    "GAVolume": "Publication", "Translation": "Publication", "ResearchWork": "Publication",
    "Paper": "ResearchWork", "Lexicon": "ResearchWork",
    "Work": "Text", "WorkTranslation": "Text",
}
ENTITY_TYPES = {"Person", "Publication", "GAVolume", "Translation", "ResearchWork", "Paper",
                "Lexicon", "Text", "Work", "WorkTranslation", "WebPage", "Concept", "Term",
                "TermRendering", "LexiconEntry", "PageCorrespondence"}


def is_a(t: str, expected: str) -> bool:
    while t:
        if t == expected:
            return True
        t = SUPERCLASS.get(t)
    return False


# predikat -> (dozvoljeni tipovi subjekta, dozvoljeni tipovi objekta ili "literal")
PREDICATES: dict[str, tuple[set, set | str]] = {
    "ek:hasAuthor": ({"Text", "Publication", "LexiconEntry"}, {"Person"}),
    "ek:hasEditor": ({"Publication"}, {"Person"}),
    "ek:translatedBy": ({"Publication", "WorkTranslation"}, {"Person"}),
    "ek:translationOf": ({"Translation", "WorkTranslation"}, {"Publication"}),
    "ek:translationOfWork": ({"WorkTranslation"}, {"Work"}),
    "ek:contains": ({"Publication"}, {"Text"}),
    "ek:hasTranslationIn": ({"Work"}, {"Publication"}),
    "ek:pageOf": ({"WebPage"}, {"Publication"}),
    "ek:presentsText": ({"WebPage"}, {"Text"}),
    "ek:citesPage": ({"WebPage"}, {"WebPage"}),
    "ek:linksTo": ({"WebPage"}, {"WebPage"}),
    "ek:nextPage": ({"WebPage"}, {"WebPage"}),
    "ek:previousPage": ({"WebPage"}, {"WebPage"}),
    "ek:cites": ({"WebPage"}, {"Publication"}),
    "ek:discussesConcept": ({"WebPage"}, {"Concept"}),
    "ek:mentionsTerm": ({"WebPage"}, {"Term"}),
    "ek:fromPage": ({"PageCorrespondence"}, {"WebPage"}),
    "ek:toPublication": ({"PageCorrespondence"}, {"Publication"}),
    "ek:correspondsTo": ({"WebPage"}, {"WebPage"}),
    "skosxl:prefLabel": ({"Concept"}, {"Term"}),
    "skosxl:altLabel": ({"Concept"}, {"Term"}),
    "skosxl:hiddenLabel": ({"Concept"}, {"Term"}),
    "ek:distinguishedFrom": ({"Term"}, {"Term"}),
    "ek:derivedFrom": ({"Term"}, {"Term"}),
    "ek:variantOf": ({"Term"}, {"Term"}),
    "ek:renderedAs": ({"Term"}, {"Term"}),
    "ek:sourceTerm": ({"TermRendering"}, {"Term"}),
    "ek:targetTerm": ({"TermRendering"}, {"Term"}),
    "ek:inPublication": ({"TermRendering"}, {"Publication"}),
    "ek:byTranslator": ({"TermRendering"}, {"Person"}),
    "ek:entryOf": ({"LexiconEntry"}, {"Publication"}),
    "ek:headword": ({"LexiconEntry"}, {"Term"}),
    "ek:describesConcept": ({"LexiconEntry"}, {"Concept"}),
    # --- literali (atributi) ---
    "dcterms:title": ({"Text", "Publication", "WebPage", "LexiconEntry"}, "literal"),
    "dcterms:alternative": ({"Text", "Publication"}, "literal"),
    "dcterms:language": ({"Text", "Publication", "WebPage"}, "literal"),
    "dcterms:date": ({"Text", "Publication"}, "literal"),
    "foaf:name": ({"Person"}, "literal"),
    "skosxl:literalForm": ({"Term"}, "literal"),
    "ek:gaNumber": ({"GAVolume", "Translation", "WorkTranslation"}, "literal"),
    "ek:abbreviation": ({"Publication"}, "literal"),
    "ek:collectionKey": ({"Publication"}, "literal"),
    "ek:pageNumber": ({"WebPage"}, "literal"),
    "ek:pageType": ({"WebPage"}, "literal"),
    "ek:charCount": ({"WebPage"}, "literal"),
    "ek:toPageRange": ({"PageCorrespondence"}, "literal"),
    "ek:entryNumber": ({"LexiconEntry"}, "literal"),
    "ek:renderingKind": ({"TermRendering"}, "literal"),
}

# ---------------------------------------------------------------------------
# Jedinstveni identifikatori
# ---------------------------------------------------------------------------

def ascii_slug(text: str) -> str:
    t = unicodedata.normalize("NFKD", norm(text))
    t = "".join(c for c in t if not unicodedata.combining(c)).lower()
    t = re.sub(r"[^a-z0-9]+", "-", t).strip("-")
    return t[:80] or "x"


def unicode_slug(text: str) -> str:
    """Čuva umlaute, ß i grčka slova (važno: 'Sein' i 'Seyn' moraju ostati različiti).
    ID mora biti JEDNOZNAČAN: ako je pojednostavljenje izgubilo informaciju (npr. "one's own" i
    "ones own", "Sein?" i "Sein", "Da/sein" i "Da sein"), dodaje se kratak heš tačnog oblika."""
    full = unicodedata.normalize("NFC", norm(text))
    t = re.sub(r"[\s/]+", "_", full)
    t = re.sub(r"[\"'<>\\^`{|}#?%\[\]]", "", t)
    lossless = t == full.replace(" ", "_") and "_" not in full and len(t) <= 100
    if not lossless:
        t = t[:90] + "~" + hashlib.sha1(full.encode("utf-8")).hexdigest()[:6]
    return t or "x"


def short_hash(*parts) -> str:
    return hashlib.sha1(json.dumps(parts, ensure_ascii=False).encode("utf-8")).hexdigest()[:12]


_ROMAN = {"I": "1", "II": "2", "III": "3"}


def norm_ga(ga: str) -> str:
    """'29/30'->'29-30', '6 I'->'6-1', '73.1'->'73-1', 'GA06-1'->'6-1', '9 '->'9'."""
    g = norm(ga).upper().replace("GA", "").strip()
    m = re.fullmatch(r"(\d+)\s*(I{1,3})", g)
    if m:
        g = f"{m.group(1)}-{_ROMAN[m.group(2)]}"
    g = re.sub(r"\s*[/.]\s*", "-", g)
    g = re.sub(r"\s+", "", g)
    return "-".join(p.lstrip("0") or "0" for p in g.split("-"))


def person_id(name: str) -> str: return f"person/{ascii_slug(name)}"
def ga_id(ga: str) -> str: return f"ga/{norm_ga(ga)}"
def pub_id(key: str) -> str: return f"pub/{key}"
def work_id(title: str, lang: str) -> str: return f"work/{lang}/{unicode_slug(title)}"
def term_id(form: str, lang: str) -> str: return f"term/{lang}/{unicode_slug(form)}"
def concept_id(form: str, lang: str) -> str: return f"concept/{lang}/{unicode_slug(form)}"


def page_id(url: str) -> str:
    p = urlparse(url)
    path = re.sub(r"\.html?$", "", p.path.strip("/"))
    if p.query:
        path += "_" + re.sub(r"[^A-Za-z0-9]+", "_", p.query)
    return f"page/{path}"


# ---------------------------------------------------------------------------
# Skladište
# ---------------------------------------------------------------------------
class KGStore:
    def __init__(self):
        self.entities: dict[str, dict] = {}
        self.facts: dict[str, dict] = {}
        self.type_conflicts: list[dict] = []
        self.method_counter: Counter = Counter()

    # -- entiteti ----------------------------------------------------------
    def entity(self, eid: str, etype: str, label: str, source: str | None = None) -> str:
        assert etype in ENTITY_TYPES, etype
        e = self.entities.get(eid)
        if e is None:
            self.entities[eid] = {"id": eid, "type": etype, "label": norm(label), "sources": []}
            e = self.entities[eid]
        elif e["type"] != etype:
            # specifičniji tip pobeđuje (npr. Publication -> Translation), inače beležimo konflikt
            if is_a(etype, e["type"]):
                e["type"] = etype
            elif not is_a(e["type"], etype):
                self.type_conflicts.append({"id": eid, "existing": e["type"], "new": etype, "source": source})
        if source and source not in e["sources"] and len(e["sources"]) < config.MAX_EVIDENCE_PER_FACT:
            e["sources"].append(source)
        return eid

    # -- činjenice ---------------------------------------------------------
    def fact(self, s: str, p: str, o, *, url: str, evidence: str, verification: str, method: str,
             literal: bool = False, lang: str | None = None, datatype: str | None = None) -> str:
        if literal:
            o = norm(str(o))
        key = (s, p, o, literal, lang, datatype)
        fid = "f_" + short_hash(*key)
        f = self.facts.get(fid)
        if f is None:
            f = {"id": fid, "subject": s, "predicate": p,
                 "object": {"literal": o, "lang": lang, "datatype": datatype} if literal else o,
                 "evidence": [], "evidence_count": 0}
            self.facts[fid] = f
        ev = {"url": url, "text": norm(evidence)[:600], "verification": verification, "method": method}
        if ev not in f["evidence"]:
            f["evidence_count"] += 1
            # ograničenje važi samo za činjenice koje se ponavljaju na svakoj stranici kolekcije
            # (autor, naslov, jezik); svi ostali dokazi (prevodi termina, pojmovi, citati) se čuvaju svi
            capped = method.startswith(config.CAPPED_METHODS)
            if not capped or len(f["evidence"]) < config.MAX_EVIDENCE_PER_FACT:
                f["evidence"].append(ev)
        self.method_counter[method] += 1
        return fid

    # -- validacija ----------------------------------------------------------
    def validate(self) -> tuple[list[dict], list[dict]]:
        """Proverava: poznat predikat, postojanje entiteta, domen/opseg, postojanje dokaza."""
        valid, rejected = [], []
        for f in self.facts.values():
            reason = self._check(f)
            (rejected if reason else valid).append({**f, "reject_reason": reason} if reason else f)
        return valid, rejected

    def _check(self, f: dict) -> str | None:
        spec = PREDICATES.get(f["predicate"])
        if spec is None:
            return "unknown_predicate"
        subj = self.entities.get(f["subject"])
        if subj is None:
            return "missing_subject_entity"
        dom, rng = spec
        if not any(is_a(subj["type"], d) for d in dom):
            return f"domain_violation:{subj['type']}"
        if rng == "literal":
            if not isinstance(f["object"], dict):
                return "expected_literal"
        else:
            if isinstance(f["object"], dict):
                return "expected_entity"
            obj = self.entities.get(f["object"])
            if obj is None:
                return "missing_object_entity"
            if not any(is_a(obj["type"], r) for r in rng):
                return f"range_violation:{obj['type']}"
        if not f["evidence"] or any(not e.get("verification") for e in f["evidence"]):
            return "unverified_evidence"
        return None

    # -- izlaz -------------------------------------------------------------
    def merge(self, other: "KGStore") -> None:
        for e in other.entities.values():
            for i, src in enumerate(e["sources"] or [None]):
                self.entity(e["id"], e["type"], e["label"], src)
        for f in other.facts.values():
            fid = None
            for ev in f["evidence"]:
                o = f["object"]
                lit = isinstance(o, dict)
                fid = self.fact(f["subject"], f["predicate"], o["literal"] if lit else o,
                                literal=lit, lang=o.get("lang") if lit else None,
                                datatype=o.get("datatype") if lit else None,
                                url=ev["url"], evidence=ev["text"], verification=ev["verification"],
                                method=ev["method"])
            if fid:   # dokazi preko limita od 5 se ne čuvaju, ali se broje
                self.facts[fid]["evidence_count"] += f.get("evidence_count", 0) - len(f["evidence"])

    def duplicate_candidates(self) -> list[dict]:
        """Mogući duplikati koji se NE spajaju automatski (odluku donosi čovek)."""
        from .textnorm import fold
        out, groups = [], defaultdict(list)
        for e in self.entities.values():
            if e["type"] == "Person":
                toks = e["label"].split()
                groups[("Person", toks[-1].lower(), toks[0][0].lower())].append(e["id"])
            elif is_a(e["type"], "Publication") or is_a(e["type"], "Text"):
                groups[("Title", fold(re.sub(r"\(.*?\)", "", e["label"])))].append(e["id"])
            elif e["type"] == "Term":
                form, _, lang = e["label"].rpartition("@")
                groups[("Term", lang, form.casefold())].append(e["id"])
            elif e["type"] == "Concept":
                groups[("Concept", e["id"].split("/")[1], fold(e["label"]))].append(e["id"])
        for key, ids in groups.items():
            if len(ids) > 1:
                note = {"Person": "isto prezime i inicijal", "Title": "isti naslov posle normalizacije",
                        "Term": "isti izraz, razlika samo u velikim/malim slovima (npr. Sein/sein – NE spajati bez provere)",
                        "Concept": "isti pojam posle uklanjanja akcenata/velikih slova (npr. grčki akcenti) – proveriti ručno"}[key[0]]
                out.append({"kind": key[0], "ids": ids, "note": note})
        return out

    def dump(self, out_dir, extra_report: dict | None = None) -> dict:
        out_dir.mkdir(parents=True, exist_ok=True)
        valid, rejected = self.validate()
        with open(out_dir / "entities.json", "w", encoding="utf-8") as fh:
            json.dump(sorted(self.entities.values(), key=lambda e: e["id"]), fh, ensure_ascii=False, indent=1)
        with open(out_dir / "facts.json", "w", encoding="utf-8") as fh:
            json.dump(valid, fh, ensure_ascii=False, indent=1)
        with open(out_dir / "rejected_facts.json", "w", encoding="utf-8") as fh:
            json.dump(rejected, fh, ensure_ascii=False, indent=1)
        report = {
            "entities_total": len(self.entities),
            "entities_by_type": dict(Counter(e["type"] for e in self.entities.values()).most_common()),
            "facts_valid": len(valid),
            "facts_rejected": len(rejected),
            "rejected_by_reason": dict(Counter(f["reject_reason"] for f in rejected).most_common()),
            "facts_by_predicate": dict(Counter(f["predicate"] for f in valid).most_common()),
            "evidence_by_method": dict(self.method_counter.most_common()),
            "type_conflicts": self.type_conflicts[:50],
            "type_conflicts_total": len(self.type_conflicts),
        }
        if extra_report:
            report.update(extra_report)
        with open(out_dir / "report.json", "w", encoding="utf-8") as fh:
            json.dump(report, fh, ensure_ascii=False, indent=1)
        return report

    @classmethod
    def load(cls, in_dir) -> "KGStore":
        st = cls()
        with open(in_dir / "entities.json", encoding="utf-8") as fh:
            for e in json.load(fh):
                st.entities[e["id"]] = e
        with open(in_dir / "facts.json", encoding="utf-8") as fh:
            for f in json.load(fh):
                st.facts[f["id"]] = f
        return st


def read_pages(path) -> tuple[list[dict], list[dict]]:
    """Čita JSONL; vraća (zapisi, greške parsiranja). Nijedna linija se ne gubi neprijavljeno."""
    pages, errors = [], []
    with open(path, encoding="utf-8") as fh:
        for i, line in enumerate(fh, 1):
            if not line.strip():
                continue
            try:
                rec = json.loads(line)
                rec["_line"] = i
                pages.append(rec)
            except json.JSONDecodeError as exc:
                errors.append({"line": i, "error": str(exc)})
    return pages, errors


def group_by(items, key):
    d = defaultdict(list)
    for it in items:
        d[key(it)].append(it)
    return d
