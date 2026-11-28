# Neo4j Aura

__Neo4j Aura__ je cloud platforma za upravljanje graf bazama podataka. U okviru nje dostupna je AuraDB, graf baza koja se može povezati sa aplikacijom.

### AuraDB Free tier
Besplatan sloj namenjen učenju, prototipovima i manjim projektima.
| Ograničenje | Vrednost | 
| --- | --- |
| Nodes | 200.000 |
| Relationships | 400.000 |
| Storage | 1 GB |

## Document Intelligence

_Document Intelligence_ je preview alat koji transformiše nestrukturirane dokumente u strukturirani graf znanja.
Automatski generiše početni model grafa, identifikuje entitete, veze i atribute, a zatim iz dokumenata izvlači podatke prema definisanom modelu.

### Proces
1. Dodavanje dokumenata
2. Generisanje modela grafa
3. Izmena i dorada modela
4. Ispravljanje grešaka
5. Import u AuraDB

Podržan je import do __20 lokalnih__ dokumenata.

### Proces obrade dokumenata

1. __Document parsing__ – izdvajanje teksta iz dokumenata.
2. __Document chunking__ – podela teksta na manje delove.
3. __Chunk embedding__ – pretvaranje delova teksta u embedding pomoću modela `gemini-embedding-001`.
4. __Entity and relationship extraction__ – izdvajanje entiteta i veza definisanih modelom grafa.
5. __Entity__ resolution – deduplikacija entiteta na osnovu vrednosti definisanog ključnog atributa, nakon pretvaranja u mala slova.
6. __Import__ – kreiranje grafa u AuraDB.

### Leksički graf

Pored izdvojenih entiteta, _Document Intelligence_ kreira i leksički graf koji povezuje dokumente, njihove delove i pronađene entitete.

| Element | Opis | 
| --- | --- |
| Document | Izvorni dokument, identifikovan pomoću _path_ atributa |
|  Chunk |  Deo dokumenta |
|  CHUNK_TO_DOCUMENT | Povezuje chunk sa izvornim dokumentom  |
|  NEXT_CHUNK | Povezuje uzastopne _chunk_-ove  |
|  NOTE_TO_CHUNK | Povezuje entitete sa _chunk_-ovima iz kojih su izdvojeni  |

Svi izdvojeni entiteti dobijaju i _Entity_ labelu.

## Rezultati

Na osnovu konteksta domena i 20 fajlova (oko 40 parsiranih HTML stranica), _Document Intelligence_ je generisao početni model grafa.

Prepoznati entiteti:
* __Philosopher__
* __Work__
* __Document__
* __Concept__

Generisane veze:
* MENTIONS_PHILOSOPHER
* AUTHORED
* REFERENCES_WORK
* REPRESENTS_WORK
* DISCUSSES_CONCEPT
* RELATES_TO_CONCEPT

Generisani model zahteva ručnu doradu, jer nisu prepoznati svi potrebni entiteti i odnosi.

### Prednosti i nedostaci

__Prednosti__
* Korišćenje cloud resursa
* Automatsko izdvajanje podataka iz dokumenata
* Generisanje početnog modela grafa

__Nedostaci__
* Model grafa zahteva značajnu ručnu doradu
* Potrebno je dodati nedostajuće entitete i veze
