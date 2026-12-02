# Kompletan parsirani korpus

U ovaj direktorijum potrebno je smestiti sledeće fajlove:

| Fajl | Opis |
|---|---|
| `pages.jsonl` | Parsirani tekstovi i metapodaci svih 14.677 dokumenata |
| `source_manifest.json` | Mapiranje parsiranih dokumenata na originalne URL-ove i RAW fajlove |

Fajl `pages.jsonl` predstavlja osnovni ulaz za determinističku i LLM ekstrakciju znanja.

Fajl `source_manifest.json` koristi se prilikom ekstrakcije hiperlinkova iz originalnih HTML dokumenata.

Korpus je pripremljen objedinjavanjem rezultata web crawlinga, parsiranjem, deduplikacijom i proverom URL identifikatora.

Stvarni podaci nisu uključeni u Git repozitorijum.
