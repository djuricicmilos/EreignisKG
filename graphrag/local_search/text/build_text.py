"""Entity Text Builder: od strukture iz grafa pravi tekst koji se embeduje.

Ključna odluka: embeduje se ono što entitet ZNAČI u grafu, ne samo njegova
oznaka. Pojam se zato opisuje svim izrazima kojima se izražava (na svim
jezicima), prevodima koji su u korpusu zabeleženi za te izraze, izrazima od
kojih se razlikuje i leksikonima koji ga tumače. Tako pitanje na engleskom
("enowning") ili na srpskom može da stigne do nemačkog pojma (Ereignis) i
kada ga oznaka sama ne bi povezala.

Pojam i izraz se i ovde ne mešaju: izrazi se ne indeksiraju kao zasebni
entiteti, nego ulaze u opis pojma koji izražavaju, uz oznaku jezika.

Nazivi polja su na srpskom jer su pitanja uglavnom na srpskom; menjaju se
u LABELS. Svaka izmena teksta menja `text_hash`, pa se pogođeni entiteti
sami ponovo embeduju pri sledećem indeksiranju.
"""
from __future__ import annotations

LABELS = {
    "concept": "Pojam",
    "alt": "Ostali izrazi",
    "renderings": "Prevodi",
    "dist": "Razlikuje se od",
    "deriv": "Izveden iz",
    "var": "Pravopisne varijante",
    "lexicon": "Leksikoni",
    "hidden": "Gramatički oblici",
    "Work": "Delo",
    "WorkTranslation": "Prevod dela",
    "Person": "Osoba",
    "Publication": "Publikacija",
    "GAVolume": "Tom Gesamtausgabe",
    "Translation": "Prevedena publikacija",
    "ResearchWork": "Istraživački rad",
    "Paper": "Naučni članak",
    "Lexicon": "Leksikon",
    "title": "Naslov",
    "name": "Ime",
    "alt_title": "Alternativni naslov",
    "author": "Autor",
    "editor": "Urednik",
    "translator": "Prevodilac",
    "of_work": "Original",
    "of_pub": "Preveden iz publikacije",
    "ga": "Oznaka GA",
    "abbr": "Skraćenica",
    "language": "Jezik",
    "date": "Godina",
    "authored": "Autor dela",
    "translated": "Prevodi",
}

MAX_CHARS = 1800        # ispod granice od 512 tokena kod e5/bge modela
MAX_ALT = 12
MAX_HIDDEN = 5
MAX_RENDERINGS = 25
MAX_RELATED = 8
MAX_LEXICON = 5
MAX_LIST = 8
SEP = "; "


def _fmt(form: str, lang: str = "") -> str:
    return f"{form} ({lang})" if lang else form


def _unique(pairs, skip=()):
    seen = set(skip)
    out = []
    for form, lang in pairs:
        key = (form, lang)
        if form and key not in seen:
            seen.add(key)
            out.append(key)
    return out


def _fit(lines: list[str]) -> str:
    """Ređa redove po prioritetu; što ne staje u MAX_CHARS otpada s kraja."""
    out, size = [], 0
    for line in lines:
        add = len(line) + (1 if out else 0)
        if size + add <= MAX_CHARS:
            out.append(line)
            size += add
        elif not out:                       # sam prvi red je predug
            out.append(line[:MAX_CHARS].rsplit(SEP.strip(), 1)[0])
            break
        else:
            break
    return "\n".join(out)


def concept_text(p) -> str:
    """`p` je extract.ConceptProfile."""
    if not p.label:
        return ""
    pref = list(p.labels["pref"])
    head = pref[0] if pref else (p.label, p.lang)
    used = {head}

    lines = [f'{LABELS["concept"]}: {_fmt(*head)}']
    if p.label != head[0]:
        lines[0] += f" — {p.label}"

    def add(key, pairs, cap):
        items = _unique(pairs, skip=used)[:cap]
        used.update(items)
        if items:
            lines.append(f"{LABELS[key]}: " + SEP.join(_fmt(f, l) for f, l in items))

    add("alt", pref[1:] + p.labels["alt"], MAX_ALT)

    # Najčešća prevodna rešenja prva; već navedeni izrazi se ne ponavljaju.
    ranked = [k for k, _ in sorted(p.renderings.items(), key=lambda kv: (-kv[1], kv[0][1], kv[0][0]))]
    add("renderings", ranked, MAX_RENDERINGS)

    add("dist", p.related["dist"], MAX_RELATED)
    add("deriv", p.related["deriv"], MAX_RELATED)
    add("var", p.related["var"], MAX_RELATED)

    if p.lexicon:
        lines.append(f'{LABELS["lexicon"]}: ' + SEP.join(p.lexicon[:MAX_LEXICON]))

    add("hidden", p.labels["hidden"], MAX_HIDDEN)
    return _fit(lines)


def biblio_text(p) -> str:
    """`p` je extract.BiblioProfile (reference su već razrešene u oznake)."""
    kind_label = LABELS.get(p.subtype or p.kind, LABELS.get(p.kind, p.kind))
    lines = [f"{kind_label}: {p.label}"]

    def add(key, values, cap=MAX_LIST):
        values = [v for v in dict.fromkeys(values) if v and v != p.label][:cap]
        if values:
            lines.append(f"{LABELS[key]}: " + SEP.join(values))

    f, r = p.fields, p.refs
    add("title", f.get("title", []))
    add("alt_title", f.get("alt_title", []))
    if p.kind == "Person":
        add("name", f.get("name", []))
    add("author", r.get("author", []))
    add("editor", r.get("editor", []))
    add("translator", r.get("translator", []))
    add("of_work", r.get("of_work", []))
    add("of_pub", r.get("of_pub", []))
    if f.get("ga"):
        lines.append(f'{LABELS["ga"]}: {f["ga"][0]}')
    add("abbr", f.get("abbr", []))
    add("language", f.get("language", []))
    add("date", f.get("date", []))
    add("authored", p.authored)
    add("translated", p.translated)
    return _fit(lines)