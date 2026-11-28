"""Normalizacija teksta i provera da li se dokaz zaista nalazi u izvornom dokumentu.

Problem: parsirani HTML ima veštačke prelome i razmake na mestima gde su bili linkovi
(npr. "beyng [ Seyns ]", "Plato\\n und \\nAristoteles"). Zato poredimo na dva nivoa:
  1. "exact"      – posle sažimanja belina (whitespace) i Unicode NFC normalizacije
  2. "normalized" – dodatno ujednačeni navodnici/crtice i uklonjeni razmaci oko zagrada
Ako dokaz nije pronađen ni na jednom nivou, činjenica se ODBACUJE.
"""
import re
import unicodedata

_PUNCT_MAP = str.maketrans({
    "“": '"', "”": '"', "„": '"', "«": '"', "»": '"',
    "‘": "'", "’": "'", "‚": "'", "`": "'",
    "–": "-", "—": "-", "‐": "-", "‑": "-",
})
_WS = re.compile(r"\s+")
_SPACE_AROUND = re.compile(r"\s*([\[\]\(\)\{\}<>,.;:!?\"'/-])\s*")


def ws(text: str) -> str:
    """Sažima sve beline u jedan razmak."""
    return _WS.sub(" ", text).strip()


def norm(text: str) -> str:
    """NFC + uklanjanje mekih crtica/BOM + sažimanje belina."""
    text = unicodedata.normalize("NFC", text or "")
    text = text.replace("­", "").replace("﻿", "").replace("​", "")
    return ws(text)


def loose(text: str) -> str:
    """Tolerantniji oblik za poređenje: ujednačeni navodnici/crtice, bez razmaka oko interpunkcije."""
    t = norm(text).translate(_PUNCT_MAP)
    return _SPACE_AROUND.sub(r"\1", t)


def fold(text: str) -> str:
    """Za poređenje naslova: mala slova, samo slova i cifre."""
    t = unicodedata.normalize("NFKD", norm(text).lower())
    t = "".join(c for c in t if not unicodedata.combining(c))
    return re.sub(r"[^0-9a-zͰ-Ͽἀ-῿]+", "", t)


class PageText:
    """Unapred izračunate verzije teksta jedne stranice (da ne normalizujemo više puta)."""

    def __init__(self, raw: str):
        self.raw = raw or ""
        self.norm = norm(self.raw)
        self.loose = loose(self.raw)

    def verify(self, evidence: str) -> str | None:
        """Vraća 'exact', 'normalized' ili None ako dokaz NIJE u dokumentu."""
        e = norm(evidence)
        if len(e) < 3:
            return None
        if e in self.norm:
            return "exact"
        if loose(e) in self.loose:
            return "normalized"
        return None

    def contains_form(self, form: str) -> bool:
        """Da li se oblik termina (npr. 'Seyn', 'ἀλήθεια') pojavljuje u tekstu."""
        f = norm(form)
        return bool(f) and (f in self.norm or loose(f) in self.loose)

    def snippet(self, start: int, end: int, pad: int = 80) -> str:
        """Isečak normalizovanog teksta oko pozicije [start, end)."""
        a = max(0, start - pad)
        b = min(len(self.norm), end + pad)
        # proširi do granice reči
        while a > 0 and self.norm[a - 1] != " ":
            a -= 1
        while b < len(self.norm) and self.norm[b] != " ":
            b += 1
        return self.norm[a:b].strip()


def title_similar(a: str, b: str) -> bool:
    """Konzervativno poređenje naslova: jednaki posle fold() ili jedan je prefiks drugog (>= 12 znakova)."""
    fa, fb = fold(a), fold(b)
    if not fa or not fb:
        return False
    if fa == fb:
        return True
    short, long_ = sorted((fa, fb), key=len)
    return len(short) >= 12 and long_.startswith(short)
