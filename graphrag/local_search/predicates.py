"""Čitljivi nazivi veza za kontekst i za rangiranje.

Nazivi su preuzeti iz ontologije v0.3.0 (rdfs:label na srpskom), jer ontologija
se ne učitava u graf. Nepoznat predikat dobija naziv iz kraja IRI-ja.
"""
from __future__ import annotations

import re

EK = "https://beyng.com/kg/ontology#"
SKOSXL = "http://www.w3.org/2008/05/skos-xl#"

PREDICATE_TEXT = {
    SKOSXL + "prefLabel": "ima osnovni izraz",
    SKOSXL + "altLabel": "ima alternativni izraz",
    SKOSXL + "hiddenLabel": "ima skriveni oblik izraza",
    EK + "distinguishedFrom": "razlikuje se od",
    EK + "derivedFrom": "izveden iz",
    EK + "variantOf": "pravopisna varijanta od",
    EK + "renderedAs": "preveden kao",
    EK + "hasAuthor": "ima autora",
    EK + "hasEditor": "urednik",
    EK + "translatedBy": "preveo/la",
    EK + "translationOf": "preveden iz publikacije",
    EK + "translationOfWork": "prevod dela",
    EK + "contains": "sadrži",
    EK + "hasTranslationIn": "preveden u publikaciji",
    EK + "describesConcept": "opisuje pojam",
    EK + "entryOf": "odrednica u",
    EK + "headword": "naslovni izraz",
    EK + "byTranslator": "prevodilac",
    EK + "inPublication": "u publikaciji",
}


def predicate_text(predicate) -> str:
    key = str(predicate)
    if key in PREDICATE_TEXT:
        return PREDICATE_TEXT[key]
    name = re.split(r"[/#]", key)[-1]
    return re.sub(r"([a-z])([A-Z])", r"\1 \2", name).replace("_", " ").lower()