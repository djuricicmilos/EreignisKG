import logging

from graphrag.graph import open_source
from graphrag.local_search.embeddings.embedders import create_embedder
from graphrag.local_search.indexing.indexer import build_index
from graphrag.local_search.storage.vector_store import EntityStore

logging.basicConfig(level=logging.INFO)

with EntityStore.connect() as store:
    report = build_index(open_source(), store, create_embedder("e5"), recreate=True)
    print(report)