from rdflib import Graph, Namespace, RDF

TTL = r"C:\Users\Marija\OneDrive - Republički zavod za statistiku\Desktop\Master\Semantički veb\Projekat 2\EreignisKG_outputs\outputs\rdf\ereignis_kg.ttl"
EK = Namespace("https://beyng.com/kg/ontology#")

print("Učitavam TTL (rdflib, može 1–2 min)...")
g = Graph().parse(TTL, format="turtle")
print("Ukupno tripleta:", f"{len(g):,}")

# čvorovi
n_concept = sum(1 for _ in g.subjects(RDF.type, EK.Concept))
n_term    = sum(1 for _ in g.subjects(RDF.type, EK.Term))
print(f"Concept: {n_concept:,} | Term: {n_term:,}")

# predikati iz tabele 03 + most expresses
print("\nPredikati (broj tripleta):")
for p in ["discussesConcept", "renderedAs", "distinguishedFrom", "derivedFrom",
          "variantOf", "mentionsTerm", "expresses"]:
    n = sum(1 for _ in g.triples((None, EK[p], None)))
    print(f"  {p:18} {n:>9,}")