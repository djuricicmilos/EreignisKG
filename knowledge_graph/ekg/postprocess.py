"""Naknadna obrada spojenog grafa – BEZ novih poziva API-ja.

1. apply_term_corrections – ručno odobrene ispravke grešaka iz izvornog teksta (curation/term_corrections.json).
   Izvorni oblik se NE briše: ostaje kao Term sa svojim dokazom i vezom ek:variantOf ka ispravljenom obliku.
2. normalize_concepts – konzervativno grupisanje nemačkih gramatičkih oblika istog pojma
   ("transzendentalen Methode" -> "transzendentale Methode", "Seyns" -> "Seyn").
   Ostali oblici postaju skosxl:hiddenLabel (SKOS: oznaka za pretragu, ne za prikaz).
   Grčki/latinski: tipografske varijante, gravis/akut i velika/mala slova (φύσις/ϕύσις/Φύσις).
   NIKAD ne spaja: razliku velikih/malih slova u nemačkom (Sein/sein), različite reči (Sein/Seyn),
   crticu (Ereignis/Er-eignis), umlaut (fordern/fördern), spiritus u grčkom (ἐν/ἕν),
   pojmove na različitim jezicima, publikacije, prevode ni osobe.
Svako spajanje se upisuje u outputs/kg/concept_merges.json radi provere.
"""
from __future__ import annotations

import json
import re
import unicodedata
from collections import defaultdict

from . import config
from .model import KGStore, concept_id, term_id
from .textnorm import norm

CURATION_DIR = config.ROOT / "curation"
ARTICLES = {"das", "der", "die", "des", "dem", "den", "ein", "eine", "eines", "einem", "einen"}
ADJ_ENDING = re.compile(r"(?:e|en|er|es|em)$")


def _load(name, default):
    p = CURATION_DIR / name
    return json.load(open(p, encoding="utf-8")) if p.exists() else default


def rebuild(st: KGStore, id_map: dict[str, str], fact_hook=None) -> KGStore:
    """Nova kopija skladišta sa preimenovanim ID-jevima. fact_hook(s, p, o) može da promeni predikat ili vrati None."""
    out = KGStore()
    for e in st.entities.values():
        nid = id_map.get(e["id"], e["id"])
        if nid not in st.entities and nid not in out.entities:
            continue  # novi entitet (npr. ispravljeni Term) se pravi kroz fact_hook/extra
        for src in e["sources"] or [None]:
            out.entity(nid, st.entities.get(nid, e)["type"], st.entities.get(nid, e)["label"], src)
    for f in st.facts.values():
        s, p, o = f["subject"], f["predicate"], f["object"]
        lit = isinstance(o, dict)
        s2 = id_map.get(s, s)
        o2 = o if lit else id_map.get(o, o)
        if fact_hook:
            r = fact_hook(s, p, o, s2, o2)
            if r is None:
                continue
            s2, p, o2 = r
        fid = None
        for ev in f["evidence"]:
            fid = out.fact(s2, p, o2["literal"] if lit else o2, literal=lit,
                           lang=o2.get("lang") if lit else None, datatype=o2.get("datatype") if lit else None,
                           url=ev["url"], evidence=ev["text"], verification=ev["verification"], method=ev["method"])
        if fid:
            out.facts[fid]["evidence_count"] += f.get("evidence_count", len(f["evidence"])) - len(f["evidence"])
    return out


# ---------------------------------------------------------------------------
def apply_term_corrections(st: KGStore) -> tuple[KGStore, list[dict]]:
    corrections = _load("term_corrections.json", [])
    log, id_map, new_terms = [], {}, []
    for c in corrections:
        old, new = term_id(c["source_form"], c["lang"]), term_id(c["corrected_form"], c["lang"])
        if old not in st.entities:
            continue
        id_map[old] = new
        old_c, new_c = concept_id(c["source_form"], c["lang"]), concept_id(c["corrected_form"], c["lang"])
        if old_c in st.entities:
            id_map[old_c] = new_c
        new_terms.append((old, new, c))
        log.append({"rule": "manual_correction", **c})
    if not id_map:
        return st, log
    # novi entiteti moraju postojati pre rebuild-a
    for old, new, c in new_terms:
        st.entity(new, "Term", f"{norm(c['corrected_form'])}@{c['lang']}")
        oc, nc = concept_id(c["source_form"], c["lang"]), concept_id(c["corrected_form"], c["lang"])
        if oc in st.entities:
            st.entity(nc, "Concept", norm(c["corrected_form"]))
    old_ids = {o for o, _, _ in new_terms}

    def hook(s, p, o, s2, o2):
        # literalForm izvornog oblika ostaje na izvornom Term-u
        if p == "skosxl:literalForm" and s in old_ids:
            return s, p, o2
        return s2, p, o2

    out = rebuild(st, id_map, hook)
    for old, new, c in new_terms:
        lf = next(f for f in st.facts.values() if f["subject"] == old and f["predicate"] == "skosxl:literalForm")
        ev = lf["evidence"][0]
        meth = "curation:term_corrections"
        out.entity(old, "Term", st.entities[old]["label"], ev["url"])
        out.fact(new, "skosxl:literalForm", c["corrected_form"], literal=True, lang=c["lang"], url=ev["url"],
                 evidence=ev["text"], verification="manual_correction", method=meth)
        out.fact(old, "ek:variantOf", new, url=ev["url"], evidence=ev["text"],
                 verification="manual_correction", method=meth)
    return out, log


# ---------------------------------------------------------------------------
QUOTES_EDGE = re.compile(r"^[\s»«„“”\"'‚‘’]+|[\s»«„“”\"'‚‘’.,;:·]+$")


def clean(form: str) -> str:
    """Uklanja navodnike oko izraza i interpunkciju na kraju: »Sein« -> Sein, τί τὸ ὄν; -> τί τὸ ὄν."""
    return QUOTES_EDGE.sub("", norm(form))


def de_base(form: str) -> str:
    toks = clean(form).replace("ß", "ss").split()
    while len(toks) > 1 and toks[0].lower() in ARTICLES:
        toks = toks[1:]
    if len(toks) > 1:  # višečlani izraz: ujednači padežne nastavke prideva (mala slova, > 5 znakova)
        toks = [ADJ_ENDING.sub("", t) if t[:1].islower() and len(t) > 5 else t for t in toks]
    return " ".join(toks)


def de_key(form: str) -> str:   # zadržano zbog testova; bez genitiva
    return de_base(form)


def grc_key(form: str) -> str:
    """Grčki: tipografske varijante slova (ϕ->φ, ϑ->θ preko NFKC), gravis->akut (položajna razlika),
    mala slova. Spiritus (ἐ/ἑ) i nedostajući akcenti se NE diraju (ἐν i ἕν su različite reči)."""
    t = unicodedata.normalize("NFKD", clean(form)).replace("\u0300", "\u0301")
    return unicodedata.normalize("NFC", t).lower()


def la_key(form: str) -> str:
    return clean(form).lower()


def normalize_concepts(st: KGStore) -> tuple[KGStore, list[dict]]:
    """Grupiše pojmove istog jezika po ključu; u svakoj grupi ostaje jedan kanonski pojam."""
    never = {tuple(sorted(pair)) for pair in _load("concept_merge_exceptions.json", [])}
    lexical = _load("concept_key_overrides.json", {})       # {"de": ["Nichts"]} – reči kojima se -s ne skida
    concepts = [e for e in st.entities.values() if e["type"] == "Concept"]
    forms = {c["id"]: c["label"] for c in concepts}
    lang_of = {c["id"]: c["id"].split("/")[1] for c in concepts}
    keys = {}
    for cid, f in forms.items():
        lang = lang_of[cid]
        keys[cid] = de_base(f) if lang == "de" else grc_key(f) if lang == "grc" else la_key(f) if lang == "la" else f
    attested = {k for cid, k in keys.items() if lang_of[cid] == "de"}
    for cid, k in list(keys.items()):  # nemački genitiv jedne reči, SAMO ako je osnovni oblik potvrđen
        if lang_of[cid] != "de" or " " in k or not k[:1].isupper() or k in lexical.get("de", []):
            continue
        for suf in ("s", "es"):          # prvo -s (Seiendes -> Seiende), pa -es (Grundes -> Grund)
            base = k[: -len(suf)]
            if k.endswith(suf) and base in attested and len(base) >= 3:
                keys[cid] = base
                break
    for cid in keys:                   # ručno zabranjeni parovi: oblik dobija sopstveni ključ
        if any(forms[cid] in pair for pair in never):
            keys[cid] = ("__own__", cid)
    groups = defaultdict(list)
    for cid, k in keys.items():
        groups[(lang_of[cid], k)].append(cid)

    sup = defaultdict(int)
    for f in st.facts.values():
        if f["predicate"] == "skosxl:prefLabel" and f["subject"] in forms:
            sup[f["subject"]] += f["evidence_count"]

    def preference(cid, key):
        f = forms[cid]
        has_article = f.split()[0].lower() in ARTICLES if " " in f else False
        upper_start = lang_of[cid] in ("grc", "la") and not f[:1].islower()
        # 1) oblik jednak ključu (osnovni oblik)  2) bez člana  3) grčki/latinski malim slovom
        # 4) bez navodnika  5) najviše dokaza  6) kraći
        return (clean(f) != key, has_article, upper_start, f != clean(f), -sup[cid], len(f), f)

    id_map, demoted, log = {}, set(), []
    for (lang, k), cids in groups.items():
        if len(cids) < 2:
            continue
        canon = min(cids, key=lambda c: preference(c, k))
        for c in cids:
            if c == canon:
                continue
            id_map[c] = canon
            demoted.add(c)
            rule = {"de": "german_inflection", "grc": "greek_orthography", "la": "latin_case"}.get(lang, lang)
            log.append({"rule": rule, "variant": forms[c], "canonical": forms[canon], "key": k,
                        "variant_id": c, "canonical_id": canon})

    def hook(s, p, o, s2, o2):
        # prefLabel spojenog oblika postaje hiddenLabel kanonskog pojma (SKOS dozvoljava samo jedan prefLabel po jeziku)
        if p == "skosxl:prefLabel" and s in demoted:
            return s2, "skosxl:hiddenLabel", o2
        return s2, p, o2

    return (rebuild(st, id_map, hook) if id_map else st), log
