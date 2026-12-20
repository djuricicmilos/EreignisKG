"""OxigraphSource: GraphSource nad pyoxigraph bazom na disku.

Dva imenovana grafa u istoj bazi, da se veze iz glavnog grafa ne mešaju sa
tvrdnjama iz grafa porekla:
  KG_GRAPH    glavni graf (ereignis_kg.ttl)
  PROV_GRAPH  graf porekla (ereignis_provenance.ttl)
select(prov=False) vidi samo glavni graf; select(prov=True) vidi oba.
"""
from __future__ import annotations

import logging
import time
from pathlib import Path

from graphrag.graph import GraphSource

log = logging.getLogger(__name__)

KG_GRAPH = "urn:ekg:graph:kg"
PROV_GRAPH = "urn:ekg:graph:provenance"


class OxigraphSource(GraphSource):
    def __init__(self, path: str | Path):
        import pyoxigraph as ox

        self._ox = ox
        Path(path).mkdir(parents=True, exist_ok=True)
        self.store = ox.Store(str(path))
        self._kg = ox.NamedNode(KG_GRAPH)
        self._prov = ox.NamedNode(PROV_GRAPH)

    def load(self, kg_path, prov_path=None, replace: bool = True) -> None:
        """Učitava turtle fajlove. `replace` prvo briše postojeće grafove."""
        for graph, path in ((self._kg, kg_path), (self._prov, prov_path)):
            if path is None:
                continue
            if replace:
                self.store.clear_graph(graph)
            t0 = time.time()
            log.info("učitavam %s ...", Path(path).name)
            self.store.bulk_load(
                path=str(path),
                format=self._ox.RdfFormat.TURTLE,
                to_graph=graph,
                lenient=True,
            )
            log.info("  gotovo, %.0fs", time.time() - t0)
        self.store.flush()

    def sizes(self) -> dict[str, int]:
        return {
            "kg": sum(1 for _ in self.store.quads_for_pattern(None, None, None, self._kg)),
            "provenance": sum(1 for _ in self.store.quads_for_pattern(None, None, None, self._prov)),
        }

    @property
    def has_provenance(self) -> bool:
        return next(iter(self.store.quads_for_pattern(None, None, None, self._prov)), None) is not None

    def select(self, query: str, prov: bool = False) -> list[dict]:
        graphs = [self._kg, self._prov] if prov else [self._kg]
        result = self.store.query(query, default_graph=graphs)
        names = [v.value for v in result.variables]
        return [
            {n: sol[n].value for n in names if sol[n] is not None}
            for sol in result
        ]

    def close(self) -> None:
        self.store.flush()