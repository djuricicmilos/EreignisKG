# GraphRAG sloj

Hibridni retrieval i odgovaranje na pitanja nad Ereignis grafom znanja.
Nadovezuje se na postojeći pipeline — **graf se ovde ne gradi, samo se čita.**

## Ulazi

| Fajl | Odakle | Čemu služi |
|---|---|---|
| `outputs/rdf/ereignis_kg.ttl` | `python build_rdf.py` | činjenice (~702.000 trojki) |
| `outputs/rdf/ereignis_provenance.ttl` | isto | dokazi (~5.180.000 trojki) |
| `data/all/pages.jsonl` | `parser/parse.py` | tekst stranica — **nije u grafu** |

Nijedan od njih nije u Git repozitorijumu. Bez njih sloj ne radi.

## Lanac

```
pitanje
  │
  ├─1─ entity linking ──────── graph.ConceptLinker
  │       izraz iz pitanja → ek:Concept, preko skos:prefLabel/altLabel/hiddenLabel
  │
  ├─2─ podgraf ─────────────── subgraph.py
  │       TermRendering, LexiconEntry, stranice (discussesConcept),
  │       paralelna mesta (PageCorrespondence)
  │       + dokazi iz grafa porekla (ek:Assertion → evidenceText)
  │
  ├─3─ vektor ──────────────── index.PassageIndex
  │       najbliži pasusi iz pages.jsonl
  │
  ├─4─ fuzija ──────────────── retrieve.Retriever
  │       graf prvo (autoritativno), pa pasusi; pasusi sa stranica
  │       koje je graf potvrdio se podižu. Izlaz: numerisani izvori [n]
  │
  └─5─ odgovor ─────────────── answer.make_answer_fn
          Claude citira [n]; bez API ključa radi ekstraktivni stub
```

## Pokretanje

Iz `knowledge_graph/`:

```powershell
pip install -r graphrag/requirements.txt

# Preporučeno: graf u Fuseki/GraphDB, pa oba grafa preko endpointa
$env:EKG_SPARQL = "http://localhost:3030/ereignis/query"

python -m graphrag.cli index --embedder tfidf
python -m graphrag.cli ask "Kako se Ereignis prevodi na engleski?"
python -m graphrag.cli ask "Koja je razlika između Sein i Seyn?" --mode graph
python -m graphrag.cli eval graphrag/questions.example.json -k 5
```

Bez `EKG_SPARQL` lokalno se učitava samo `ereignis_kg.ttl`. Graf porekla
tada zahteva `--evidence`, što u rdflib znači 5,18M trojki u memoriji —
izvodljivo, ali bolno. **Zato endpoint.**

Za probu nad malim delom korpusa: `python -m graphrag.cli index --limit 500`.

## Režimi

`--mode hybrid` (podrazumevano), `graph`, `vector`. Poslednja dva postoje
da bi evaluacija mogla da pokaže šta graf dodaje u odnosu na čist
vektorski retrieval. To je glavni rezultat ovog sloja.

## Odluke

- **Pojam se traži preko literala, ne kroz SKOS-XL.** `rdf_build.py:264-274`
  radi dumb-down i upisuje `skos:prefLabel "Ereignis"@de` direktno na pojam,
  pa je povezivanje jedan hop umesto `Concept → Term → literalForm`.
- **Engleski izraz vodi na nemački pojam.** Prevod je `skos:altLabel` istog
  pojma, pa pitanje na engleskom stiže do izvornog pojma — to je posledica
  modelerske odluke da pojam postoji samo za izvorni izraz.
- **Duže poklapanje pobeđuje**, i tačno pre presavijenog: „Wahrheit des
  Seyns" pre „Seyn". `graph.fold` uklanja akcente zbog starogrčkog, ali se
  koristi samo kao rezerva — inače bi se izgubila razlika `Sein`/`sein`,
  koju pipeline svesno čuva.
- **Citat je iz grafa porekla, ne iz pasusa.** Za svaku činjenicu se traži
  `ek:Assertion` i uzima `ek:evidenceText` + `prov:wasDerivedFrom` +
  `ek:verification`. Time odgovor citira verifikovan isečak, a ne parafrazu.
  To je ono što običan RAG nad istim tekstom ne može.
- **Tekst nije u grafu.** Vektorski indeks se gradi iz `pages.jsonl`, a sa
  grafom se spaja preko `graph.page_iri(url)` — isto kodiranje kao
  `rdf_build.page_uri`, inače se čvorovi ne poklapaju.
- **Embeder je zamenljiv.** `TfidfEmbedder` (`char_wb` 3–5, bez uklanjanja
  akcenata) radi odmah i dobro trpi nemačke složenice. Za ozbiljne rezultate
  `SentenceTransformerEmbedder`.

## Šta ostaje da se uradi

- [ ] Popuniti `questions.example.json` stvarnim URL-ovima (sada je prazno,
      pa evaluacija vraća nule). Bez toga nema metrika.
- [ ] Baseline „site search" nad beyng.com u `evaluate.py`, da se vidi šta
      graf dodaje u odnosu na običnu pretragu sajta.
- [ ] Merenje tačnosti odgovora, ne samo retrievala (ručno ili LLM-as-judge).
- [ ] Probati `SentenceTransformerEmbedder` i uporediti sa TF-IDF.
- [ ] `ek:mentionsTerm` se još ne koristi u retrievalu, samo
      `ek:discussesConcept`.

## Testovi

`tests/test_graphrag.py` — rade bez korpusa i bez pravog grafa (mali graf se
sastavlja u memoriji, u obliku koji `rdf_build.py` upisuje):

```powershell
pytest tests/test_graphrag.py -q
```
