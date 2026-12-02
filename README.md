# Ereignis KG – Knowledge Graph

Graf znanja izgrađen nad sadržajem sajta [beyng.com](https://www.beyng.com/), posvećenog filozofiji Martina Hajdegera. Cilj je povezivanje dela, publikacija, autora, filozofskih pojmova i prevodnih rešenja sa proverljivim izvorima, kao osnova za semantičku pretragu, SPARQL upite i GraphRAG.

## Pipeline izgradnje grafa

1. **Prikupljanje i priprema korpusa** – distribuirani web crawling, objedinjavanje crawl baza, parsiranje HTML/PDF dokumenata, povezivanje sa izvornim URL-ovima i uklanjanje identičnih duplikata. Ulaz za ekstrakciju je `pages.jsonl`, sa tekstom i metapodacima dokumenata.
2. **Deterministička ekstrakcija** (`ekg/deterministic.py`, `ekg/link_extract.py`) – pravila nad URL-ovima, naslovima, zaglavljima i sadržajem izdvajaju bibliografske podatke, osobe, dela, publikacije, paginaciju i eksplicitne terminološke odnose. Dodatna faza analizira originalne HTML hiperlinkove uz manifest izvora i crawl bazu.
3. **LLM ekstrakcija** (`ekg/llm_extract.py`) – Claude iz tekstualnih segmenata izdvaja pojmove o kojima se raspravlja, prevodna rešenja i odnose među izrazima (`distinguishedFrom`, `derivedFrom`, `variantOf`). Prompt zahteva eksplicitne dokaze iz datog teksta. Segmenti su ciljano do 8.000 karaktera, uz preklapanje od 400 i deljenje prema pasusima kada je moguće. Odgovori u JSON formatu se validiraju i keširaju; koriste se Batch API i po potrebi pojedinačni pozivi.
4. **Objedinjavanje i entity resolution** (`ekg/model.py`, `ekg/postprocess.py`) – deduplikacija entiteta i činjenica, provera domena i opsega prema implementiranim pravilima, konzervativna normalizacija pojmova i ručna kuracija. Kandidati za dodatno spajanje i izvršena spajanja evidentiraju se u izveštajima.
5. **RDF i validacija** (`ekg/rdf_build.py`, `build_rdf.py`) – RDFLib generiše glavni graf i poseban graf porekla znanja u Turtle formatu. Dokazi se ponovo proveravaju prema izvorima, a struktura grafa SPARQL upitima.
6. **Vizuelizacija** (`visualize.py`) – interaktivno istraživanje podgrafova i kompletne mreže, sa pretragom, filterima i pristupom dokazima u detaljnom prikazu.

## Ontologija

[ereignis_ontology.ttl](ontology/ereignis_ontology.ttl) – OWL ontologija v0.3.0: **18 klasa, 31 objektno svojstvo i 13 svojstava podataka**. Koristi RDF/RDFS, OWL, SKOS, SKOS-XL, Dublin Core, FOAF i PROV-O.

| Oblast | Klase | Primeri veza |
| --- | --- | --- |
| Bibliografski sloj | `Person`, `Text`, `Work`, `WorkTranslation`, `Publication`, `GAVolume`, `Translation`, `ResearchWork`, `Paper`, `Lexicon` | `hasAuthor`, `translatedBy`, `translationOfWork`, `contains` |
| Terminološki sloj | `Concept`, `Term`, `TermRendering`, `LexiconEntry` | `expresses`, `renderedAs`, `sourceTerm`, `targetTerm`, `inPublication`, `byTranslator` |
| Izvori i veze | `WebPage`, `PageCorrespondence` | `pageOf`, `presentsText`, `discussesConcept`, `mentionsTerm`, `linksTo`, `citesPage`, `correspondsTo`, `nextPage`, `previousPage` |
| Poreklo znanja | `Assertion`, `ExtractionRun` | `prov:wasDerivedFrom`, `prov:wasGeneratedBy`, RDF reifikacija |

Prostor imena ontologije: `https://beyng.com/kg/ontology#`. Resursi koriste stabilne identifikatore, a `WebPage` kodirani URL izvornog dokumenta.

### Pretpostavke i odluke modeliranja

- **Delo nije publikacija:** razlikuju se originalno delo, konkretan prevod dela i publikacija koja ih sadrži. Jedan prevod može biti objavljen u više publikacija.
- **Pojam nije izraz:** `Concept` predstavlja modelovani pojam, a `Term` je jezički izraz (SKOS-XL oznaka sa jezičkim tagom). Pojmovi se inicijalno formiraju od nemačkih, starogrčkih i latinskih izraza; drugi jezici predstavljaju se kao izrazi i mogu biti povezani sa pojmovima kao prevodne oznake. Ista reč ne garantuje isto značenje u svim kontekstima.
- **Prevod nije univerzalna ekvivalencija:** `TermRendering` modeluje konkretan odnos izvornog i ciljnog izraza, uz publikaciju i prevodioca kada su poznati. Identitet rešenja zasniva se na paru izraza i publikaciji. Prevodilac se ponekad pridružuje na osnovu bibliografskih podataka, ne samo eksplicitnog navoda.
- **Normalizacija je konzervativna:** gramatičke i tipografske varijante istog jezika mogu se grupisati, uz očuvanje izraza kao oznaka za pretragu. Ne poistovećuju se automatski `Sein`/`Seyn`, `Ereignis`/`Er-eignis`, `Sein`/`sein` niti pojmovi različitih jezika. Izuzeci i ručne korekcije nalaze se u `curation/`.
- **Hiperlink nije nužno citat:** `linksTo` označava direktan link; `citesPage`, paginacione i navigacione veze zahtevaju dodatne eksplicitne signale. Dvosmisleni i tehnički linkovi ostaju u auditu. Paralelne stranice ne znače identičan tekst.
- **Sledljivost znanja:** svaka ekstrahovana činjenica ima dokaz, izvor i metodu. Za svaki sačuvani dokaz formira se `Assertion` čvor u grafu porekla; ponovljeni bibliografski dokazi mogu biti ograničeni. Izvedene RDF oznake nisu zasebno reifikovane.
- **Otvoreni svet:** odsustvo činjenice ne znači da je ona netačna. Verifikacija dokaza potvrđuje njegovu prisutnost u izvoru, ne nužno semantičku ispravnost interpretacije. SPARQL provere nisu potpuna OWL validacija niti stručna filozofska evaluacija.

## Rezultati – kompletan pripremljeni korpus

| Pokazatelj | Vrednost |
| --- | ---: |
| Ulazni dokumenti (14.543 HTML + 134 PDF) | 14.677 |
| Obrađeni dokumenti / WebPage entiteti | 13.186 |
| Determinističke činjenice (uključujući 16.944 nove iz linkova) | 103.933 |
| Uspešno obrađeni LLM segmenti | 15.320 / 15.321 |
| Domenski entiteti | 98.962 |
| Concept / Term / TermRendering | 15.382 / 40.255 / 27.938 |
| RDF tripleti glavnog grafa | 702.552 |
| RDF tripleti grafa porekla | 5.180.618 |
| Verifikovani sačuvani dokazi / nepronađeni | 575.603 / 0 |
| Uspešne implementirane SPARQL provere | 8/8 |

Ograničenja: korpus nije garancija pokrivenosti celog sajta; preskočeni su 1.491 zapis bez upotrebljivog sadržaja, 39 kratkih tekstova za LLM i jedan neuspešan LLM segment. OCR za skenirane PDF-ove nije rađen, a PDF hiperlinkovi nisu ekstrahovani.

## Pokretanje (iz `knowledge_graph/`)

```powershell
pip install -r requirements.txt
$env:EKG_DATA = "$PWD\data\all\pages.jsonl"
python run_extract.py deterministic --links
python run_extract.py verify det
python run_extract.py llm-estimate --scope all
python run_extract.py llm-batch-submit --scope all --batch-size 2000
python run_extract.py llm-batch-collect --wait
python run_extract.py merge --scope all
python run_extract.py verify kg
python build_rdf.py
python visualize.py --open
```

Za ekstrakciju linkova potrebni su i `data/all/source_manifest.json`, `data/raw.zip` i `data/merged_round_1/crawl.db`. Za nove LLM pozive potreban je `ANTHROPIC_API_KEY` u lokalnom `.env`; pozivi se naplaćuju. Sačuvati `outputs/llm/cache/`. Ako su rezultati već dostupni, nema potrebe ponavljati ekstrakciju.

## Gde pogledati graf znanja?

| Lokalni fajl | Namena |
| --- | --- |
| `outputs/viz/ereignis_kg.html` | Detaljan interaktivni prikaz: pretraga pojmova (npr. Ereignis), prevodna rešenja, podgrafovi, dokazi i linkovi ka izvorima. Otvoriti u pregledaču. |
| `outputs/viz/ereignis_full.html` | Kompletna interaktivna mreža (WebGL). |
| `outputs/viz/ereignis_kg.gexf` | Analiza mreže u Gephi-ju. |
| `outputs/rdf/ereignis_kg.ttl` | Glavni RDF graf za SPARQL, GraphDB ili druge RDF alate. |
| `outputs/rdf/ereignis_provenance.ttl` | Graf porekla znanja i dokaza. |

Primer upita: `python build_rdf.py --query queries/01_prevodi_ereignis.rq`. Ostali primeri su u [queries/](queries/). RDF graf se može učitati zajedno sa ontologijom u Protégé ili GraphDB.

Korpus i generisani rezultati nisu deo Git repozitorijuma (`data/`, `outputs/` su lokalni). Za pregled već generisanog grafa potrebno je preuzeti izlazne fajlove iz zajedničkog prostora tima ili ih lokalno generisati. Ovaj repozitorijum trenutno ne sadrži javno hostovanu vizuelizaciju.
