"""Jednokratno učitavanje oba grafa u Oxigraph bazu na disku."""
import logging
from pathlib import Path

from graphrag import config
from graphrag.local_search.storage.oxigraph_source import OxigraphSource

logging.basicConfig(level=logging.INFO, format="%(asctime)s %(message)s")
RDF = Path("knowledge_graph/outputs/rdf")

src = OxigraphSource(config.OXIGRAPH_PATH)
src.load(RDF / "ereignis_kg.ttl", RDF / "ereignis_provenance.ttl")
print(src.sizes())
src.close()