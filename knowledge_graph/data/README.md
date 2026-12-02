# Ulazni podaci

Ovaj direktorijum sadrži ulazne podatke za izgradnju Ereignis grafa znanja nad kompletnim korpusom sajta beyng.com.

## Očekivana struktura

| Fajl | Namena |
|---|---|
| `all/pages.jsonl` | Parsirani korpus dokumenata |
| `all/source_manifest.json` | Mapiranje dokumenata na originalne izvore |
| `merged_round_1/crawl.db` | SQLite baza rezultata web crawlinga |
| `raw.zip` | Arhiva originalnih HTML i PDF dokumenata |

Kompletan korpus sadrži 14.677 dokumenata:
- 14.543 HTML dokumenta
- 134 PDF dokumenta

Zbog veličine podataka i mogućih ograničenja distribucije izvornog sadržaja, stvarni podaci nisu uključeni u Git repozitorijum.

Podrazumevana konfiguracija koristi `all/pages.jsonl`, dok su ostali fajlovi potrebni za ekstrakciju hiperlinkova i povezivanje sa originalnim izvorima.

Direktorijum `worker_0` pripada prethodnom eksperimentu i više nije potreban za aktuelnu verziju projekta.
