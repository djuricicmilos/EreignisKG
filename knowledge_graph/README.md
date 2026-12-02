# EKG-Exp1 – Ereignis KG: ekstrakcija entiteta i veza

Korak 1 od 3 (ekstrakcija → RDF graf → vizuelizacija). Ulaz: `data/worker_0/pages.jsonl`.

## Struktura

```
EKG-Exp1/
├── data/worker_0/pages.jsonl      ulaz (4.186 dokumenata, worker 0)
├── ontology/ereignis_ontology.ttl ontologija v0.2
├── ekg/
│   ├── config.py                  putanje, model, cene, veličina chunk-a
│   ├── textnorm.py                normalizacija teksta + provera dokaza
│   ├── model.py                   ID-jevi, skladište činjenica, deduplikacija, validacija domena/opsega
│   ├── deterministic.py           pravila nad URL-om, naslovima, zaglavljima i podnožjima
│   └── llm_extract.py             Claude: izbor kandidata, chunking, sync/batch, keš, validacija
├── tests/test_pipeline.py
├── run_extract.py                 komandna linija
├── requirements.txt
└── .env.example
```

## Instalacija (Windows, PowerShell, iz korena projekta)

```powershell
py -3.12 -m venv .venv
.\.venv\Scripts\Activate.ps1
pip install -r requirements.txt
```
U PyCharm-u: *Settings → Project → Python Interpreter → Add → Existing → `.venv\Scripts\python.exe`*.

## Pokretanje

```powershell
python run_extract.py deterministic      # bez API-ja, ~10 s, svih 4.186 dokumenata
python run_extract.py verify det         # nezavisna provera svakog dokaza u izvornom zapisu
python -m pytest -q                      # testovi

# --- Claude (potreban API ključ u .env) ---
python run_extract.py llm-estimate                 # procena tokena i cene, NIŠTA se ne šalje
python run_extract.py llm-sync --limit 20          # proba na 20 delova teksta
python run_extract.py llm-batch-submit             # ostatak kroz Batches API (-50%)
python run_extract.py llm-batch-collect --wait     # preuzimanje rezultata
python run_extract.py merge                        # spajanje + validacija -> outputs/kg/
python run_extract.py verify kg
```

## Izlaz (JSON)

`outputs/<det|llm|kg>/`:
- `entities.json` – `{id, type, label, sources[]}`
- `facts.json` – `{id, subject, predicate, object, evidence[{url, text, verification, method}], evidence_count}`;
  objekat je ID entiteta ili `{literal, lang, datatype}`
- `rejected_facts.json` – činjenice koje nisu prošle validaciju, sa razlogom
- `report.json` – brojevi obrađenih/preskočenih/neuspešnih dokumenata, činjenice po predikatu i pravilu
- `skipped.json`, `failed.json`, `review.json`, `duplicate_candidates.json`

## Ručna kuracija (bez API-ja)

- `curation/term_corrections.json` – ispravke grešaka iz izvora; izvorni oblik ostaje sačuvan (`ek:variantOf`).
- `curation/concept_merge_exceptions.json` – parovi oblika koje `merge` NE sme da spoji, npr. `[["Seiendes", "Seienden"]]`.
- Posle `merge` pregledaj `outputs/kg/concept_merges.json` i `outputs/kg/duplicate_candidates.json`.

Keš (`outputs/llm/cache/`) ostaje važeći dok se ne promene `EKG_MODEL`, `PROMPT_VERSION`,
`CHUNK_CHARS`, `CHUNK_OVERLAP` ili tekst u `pages.jsonl`.

## RDF graf (Turtle)

```powershell
python build_rdf.py                                   # outputs\rdf\ereignis_kg.ttl + ereignis_provenance.ttl + provere
python build_rdf.py --no-provenance                   # samo graf činjenica (brže)
python build_rdf.py --check                           # samo SPARQL provere
python build_rdf.py --query queries\01_prevodi_ereignis.rq
```
- `ereignis_kg.ttl` – entiteti i činjenice; URI stranice = njen originalni URL.
- `ereignis_provenance.ttl` – jedan `ek:Assertion` po dokazu (rdf:subject/predicate/object, prov:wasDerivedFrom, ek:evidenceText).
- U Protégé / GraphDB učitaj i `ontology\ereignis_ontology.ttl`.

## Interaktivna vizuelizacija

```powershell
python build_rdf.py --no-provenance   # dovoljno za vizuelizaciju (ako ereignis_kg.ttl već postoji, preskoči)
python visualize.py --open            # outputs\viz\ereignis_kg.html   – podgrafovi, atributi, citati
                                      # outputs\viz\ereignis_full.html – CEO graf (WebGL, sigma.js)
                                      # outputs\viz\ereignis_kg.gexf   – ceo graf za Gephi
```
- Pretraga (bez obzira na akcente/umlaute), brzi primeri, filteri tipova entiteta i veza.
- Podgrafovi: „okolina čvora" (dubina 1–3, limit čvorova, čvorišta se ne šire) i „prevodi pojma/izraza".
- Klik na čvor: atributi, izvorne stranice, sve veze. Klik na vezu: doslovni citat + link na beyng.com.
- Dupli klik: proširi čvor. Link na podgraf: `ereignis_kg.html#q=Ereignis&mode=tr`.
- Isprekidane veze „razmatra pojam (preko stranica)" su izvedene samo za pregled i nisu deo RDF grafa.

### Ceo graf
- `ereignis_full.html`: svih ~29.000 čvorova i ~63.000 veza, boje po tipu, veličina po broju veza.
  Raspored (ForceAtlas2) se računa u pozadini ~2,5 min i vidi se kako nastaje; istraživanje je moguće odmah.
- Prelaz mišem ističe susede, klik prikazuje veze i link „Otvori podgraf u detaljnom prikazu".
- „Rasporedi samo izabrane tipove": npr. samo pojmovi + publikacije + osobe + prevodna rešenja – mnogo čitljivije.
- `ereignis_kg.gexf` otvori u Gephi (File → Open), Layout → ForceAtlas 2, boje su već upisane.

## Proširenje v0.3.0 – ekstrakcija znanja iz hiperlinkova

Opciona deterministička faza (`--links`) koristi originalne HTML dokumente, manifest
sa SHA-256 heševima i objedinjenu crawl bazu. Ne menja tekst `pages.jsonl`, Claude
prompt, chunking, identifikatore poslova ili prethodni keš.

### Ulazni fajlovi

- `data/all/pages.jsonl` i `data/all/source_manifest.json` iz ispravljenog korpusa
- `data/raw.zip` – kompletna originalna RAW arhiva (HTML i PDF)
- `data/merged_round_1/crawl.db` – iz dostavljenog `data.zip`

Putanje se mogu promeniti preko `EKG_DATA`, `EKG_LINK_MANIFEST`, `EKG_LINK_RAW_ZIP`
i `EKG_LINK_CRAWL_DB`. U PowerShell-u iz korena originalnog projekta:

```powershell
python -m pip install -r requirements.txt
$env:EKG_DATA = "$PWD\data\all\pages.jsonl"
python run_extract.py deterministic --links
python run_extract.py verify det
python -m pytest -q
python run_extract.py llm-estimate --scope all
```

`--links` je opt-in: stari eksperiment ostaje ponovljiv bez opcije. Rezultati se
upisuju u postojeći `outputs/deterministic/`, zato prvo sačuvati prethodne rezultate.
Ne brisati `outputs/llm/cache/`. Nakon kompletne LLM ekstrakcije: `merge --scope all`,
`verify kg`, `build_rdf.py`, `visualize.py`. Prilikom verifikacije zadržati RAW,
manifest i bazu na istim putanjama. SPARQL: `queries/07_citirane_stranice.rq`.

### Pravila i ograničenja

- Tačno poklapanje normalizovanog para (src, dst) sa crawl bazom, provera heša
  izvornog HTML-a; fragment cilja sačuvan u dokazu i auditu, RDF čvor je stranica.
- `citesPage` i postojeći `cites`: numerisana napomena sa eksplicitnim signalom
  citiranja i brojem koji odgovara ciljnoj stranici; ili eksplicitno upućivanje na
  odeljak sa fragmentom. Sam numerički link ne znači citiranje.
- `correspondsTo`: eksplicitna paginaciona oznaka i već poznat bibliografski odnos
  prevoda. Ne izjednačava cele tekstove stranica.
- `nextPage`/`previousPage`: eksplicitna navigaciona oznaka i uzastopni brojevi
  stranica unutar iste poznate publikacije.
- `linksTo`: preostali direktni linkovi između jednoznačno identifikovanih
  WebPage čvorova; nisu automatski semantičke reference.
- Tehnički, eksterni, nepoznati, samoreferentni i dvosmisleni linkovi ostaju u
  auditu. `beyng.is` se ne poistovećuje automatski sa `beyng.com`. TOC kandidati
  ne stvaraju automatski `contains` niti identitet prevoda. PDF hiperlinkovi se
  ne ekstrahuju u ovoj verziji.
- `outputs/deterministic/link_audit.jsonl` čuva svako pojavljivanje HTML linka
  (uključujući izostavljene), originalni href, ciljni URL sa fragmentom, anchor,
  kontekst, klasifikaciju i dokaz. `report.json` sadrži brojeve novih činjenica
  po predikatu. `verify` ponovo proverava pojavljivanje linka iz RAW HTML-a i
  crawl baze; ne dokazuje stručnu semantičku ispravnost klasifikacije.
- Opšte i navigacione veze su podrazumevano skrivene u detaljnom prikazu; mogu se
  uključiti filterom. Kompletan graf ih prikazuje.
