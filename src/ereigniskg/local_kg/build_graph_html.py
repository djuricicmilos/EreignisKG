#!/usr/bin/env python3
"""Interaktivna HTML vizuelizacija grafa znanja direktno iz extractions JSONL fajla.

Ne koristi Neo4j ni dodatne pakete, samo standardnu biblioteku.

Primer:
    uv run python scripts/build_graph_html.py data/merged_round_1/extractions_test.jsonl -o graph_test.html

Za rad bez interneta (vis-network se inače učitava sa CDN-a):
    uv run python scripts/build_graph_html.py extractions_test.jsonl -o graph_test.html --vis-js vis-network.min.js
"""
from __future__ import annotations

import argparse
import hashlib
import json
import logging
import unicodedata
from collections import Counter
from pathlib import Path
from typing import Any, Iterator

logger = logging.getLogger("build_graph_html")

VIS_CDN = "https://unpkg.com/vis-network@9.1.9/standalone/umd/vis-network.min.js"
MAX_TYPE_SLOTS = 8
MAX_EVIDENCE = 3


def norm_name(value: str) -> str:
    value = unicodedata.normalize("NFKC", value).casefold()
    return " ".join(value.split())


def entity_id(entity_type: str, name: str) -> str:
    """Isti ID kao u Neo4j loaderu, da bi rezultati bili uporedivi."""
    canonical = f"{entity_type}|{norm_name(name)}"
    return hashlib.sha256(canonical.encode("utf-8")).hexdigest()[:32]


def iter_jsonl(path: Path) -> Iterator[dict[str, Any]]:
    with path.open(encoding="utf-8") as handle:
        for line_no, line in enumerate(handle, 1):
            line = line.strip()
            if not line:
                continue
            try:
                yield json.loads(line)
            except json.JSONDecodeError as exc:
                logger.warning("Preskačem neispravan red %d: %s", line_no, exc)


def build_graph(path: Path, max_nodes: int | None = None) -> dict[str, Any]:
    entities: dict[str, dict[str, Any]] = {}
    edges: dict[tuple[str, str, str], dict[str, Any]] = {}
    page_index: dict[str, int] = {}
    pages: list[dict[str, str]] = []
    stats = Counter()

    def page_ref(url: str, title: str) -> int:
        if url not in page_index:
            page_index[url] = len(pages)
            pages.append({"url": url, "title": title})
        elif title and not pages[page_index[url]]["title"]:
            pages[page_index[url]]["title"] = title
        return page_index[url]

    for record in iter_jsonl(path):
        stats["chunks"] += 1
        chunk_id = str(record.get("chunk_id") or f"chunk-{stats['chunks']}")
        page = page_ref(str(record.get("page_url") or ""), str(record.get("page_title") or ""))

        by_name: dict[str, str] = {}
        by_alias: dict[str, str] = {}
        for raw in record.get("entities") or []:
            name = str(raw.get("name") or "").strip()
            if not norm_name(name):
                continue
            etype = str(raw.get("entity_type") or "unknown")
            eid = entity_id(etype, name)
            stats["entity_mentions"] += 1
            entity = entities.setdefault(
                eid,
                {"id": eid, "name": name, "type": etype, "description": "", "aliases": set(),
                 "chunks": set(), "pages": set(), "evidence": []},
            )
            description = str(raw.get("description") or "")
            if len(description) > len(entity["description"]):
                entity["description"] = description
            aliases = [str(a) for a in raw.get("aliases") or [] if str(a).strip()]
            entity["aliases"].update(a for a in aliases if norm_name(a) != norm_name(entity["name"]))
            entity["chunks"].add(chunk_id)
            entity["pages"].add(page)
            evidence = str(raw.get("evidence") or "").strip()
            if evidence and len(entity["evidence"]) < MAX_EVIDENCE:
                entity["evidence"].append({"text": evidence, "page": page})
            by_name[norm_name(name)] = eid
            for alias in aliases:
                by_alias.setdefault(norm_name(alias), eid)

        for raw in record.get("relations") or []:
            stats["relations_raw"] += 1
            src_key = norm_name(str(raw.get("source_entity") or ""))
            dst_key = norm_name(str(raw.get("target_entity") or ""))
            src = by_name.get(src_key) or by_alias.get(src_key)
            dst = by_name.get(dst_key) or by_alias.get(dst_key)
            if not src or not dst:
                stats["relations_dropped"] += 1
                continue
            if src_key not in by_name or dst_key not in by_name:
                stats["relations_via_alias"] += 1
            predicate = str(raw.get("predicate") or "related_to")
            other = str(raw.get("other_predicate") or "").strip()
            label = other or predicate
            edge = edges.setdefault(
                (src, label, dst),
                {"from": src, "to": dst, "predicate": label, "count": 0, "evidence": []},
            )
            edge["count"] += 1
            evidence = str(raw.get("evidence") or "").strip()
            if evidence and len(edge["evidence"]) < MAX_EVIDENCE:
                edge["evidence"].append({"text": evidence, "page": page})

    degree = Counter()
    for src, _, dst in edges:
        degree[src] += 1
        degree[dst] += 1

    if max_nodes and len(entities) > max_nodes:
        ranked = sorted(entities, key=lambda eid: (len(entities[eid]["chunks"]), degree[eid]), reverse=True)
        keep = set(ranked[:max_nodes])
        entities = {eid: entities[eid] for eid in ranked[:max_nodes]}
        edges = {k: v for k, v in edges.items() if k[0] in keep and k[2] in keep}
        degree = Counter()
        for src, _, dst in edges:
            degree[src] += 1
            degree[dst] += 1

    type_counts = Counter(e["type"] for e in entities.values())
    types = [t for t, _ in type_counts.most_common()]

    nodes = [
        {
            "id": e["id"],
            "name": e["name"],
            "type": e["type"],
            "description": e["description"],
            "aliases": sorted(e["aliases"]),
            "mentions": len(e["chunks"]),
            "pages": sorted(e["pages"]),
            "evidence": e["evidence"],
            "degree": degree[e["id"]],
        }
        for e in entities.values()
    ]
    edge_list = [dict(edge, id=f"e{i}") for i, edge in enumerate(edges.values())]

    return {
        "meta": {
            "source": path.name,
            "chunks": stats["chunks"],
            "pages": len(pages),
            "entity_mentions": stats["entity_mentions"],
            "relations_raw": stats["relations_raw"],
            "relations_dropped": stats["relations_dropped"],
            "relations_via_alias": stats["relations_via_alias"],
        },
        "types": [{"name": t, "count": type_counts[t]} for t in types],
        "maxSlots": MAX_TYPE_SLOTS,
        "nodes": nodes,
        "edges": edge_list,
        "pages": pages,
    }


def render_html(graph: dict[str, Any], vis_js: Path | None) -> str:
    data = json.dumps(graph, ensure_ascii=False).replace("</", "<\\/")
    if vis_js:
        script = "<script>" + vis_js.read_text(encoding="utf-8").replace("</script", "<\\/script") + "</script>"
    else:
        script = f'<script src="{VIS_CDN}"></script>'
    return (
        HTML_TEMPLATE.replace("__VIS_SCRIPT__", script)
        .replace("__TITLE__", f"Ereignis KG · {graph['meta']['source']}")
        .replace("__DATA__", data)
    )


HTML_TEMPLATE = r"""<!DOCTYPE html>
<html lang="sr-Latn">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>__TITLE__</title>
__VIS_SCRIPT__
<style>
.viz-root {
  color-scheme: light;
  --surface-1: #ffffff; --page: #f9f9f9; --text-primary: #191919; --text-secondary: #666666;
  --hairline: #e7e7e7; --baseline: #c2c2c2; --border: rgba(11,11,11,0.10); --accent: #257de0;
}
@media (prefers-color-scheme: dark) {
  :root:where(:not([data-theme="light"])) .viz-root {
    color-scheme: dark;
    --surface-1: #191919; --page: #0b0b0b; --text-primary: #efefef; --text-secondary: #9c9c9c;
    --hairline: #303030; --baseline: #474747; --border: rgba(255,255,255,0.10); --accent: #338ced;
  }
}
:root[data-theme="dark"] .viz-root {
  color-scheme: dark;
  --surface-1: #191919; --page: #0b0b0b; --text-primary: #efefef; --text-secondary: #9c9c9c;
  --hairline: #303030; --baseline: #474747; --border: rgba(255,255,255,0.10); --accent: #338ced;
}
* { box-sizing: border-box; }
html, body { margin: 0; height: 100%; }
.viz-root {
  height: 100vh; display: grid; grid-template-rows: auto 1fr; background: var(--page);
  color: var(--text-primary); font: 14px/1.45 system-ui, -apple-system, "Segoe UI", sans-serif;
}
header { padding: 12px 20px; border-bottom: 1px solid var(--hairline); background: var(--surface-1); }
header h1 { margin: 0; font-size: 16px; font-weight: 600; }
header p { margin: 2px 0 0; color: var(--text-secondary); font-size: 13px; }
.layout { display: grid; grid-template-columns: 1fr 360px; min-height: 0; }
.stage { position: relative; min-width: 0; min-height: 0; background: var(--surface-1); }
.tabs { position: absolute; top: 12px; left: 12px; z-index: 2; display: flex; gap: 4px;
  background: var(--surface-1); border: 1px solid var(--border); border-radius: 8px; padding: 3px; }
.tabs button { border: 0; background: transparent; color: var(--text-secondary); padding: 4px 12px;
  border-radius: 6px; font: inherit; cursor: pointer; }
.tabs button[aria-selected="true"] { background: var(--page); color: var(--text-primary); font-weight: 600; }
#graph, #table-view { position: absolute; inset: 0; }
#table-view { overflow: auto; padding: 56px 20px 20px; display: none; }
#empty { position: absolute; inset: 0; display: none; align-items: center; justify-content: center;
  color: var(--text-secondary); }
aside { border-left: 1px solid var(--hairline); background: var(--surface-1); overflow-y: auto; padding: 16px; }
aside section + section { margin-top: 20px; padding-top: 16px; border-top: 1px solid var(--hairline); }
aside h2 { margin: 0 0 8px; font-size: 12px; font-weight: 600; color: var(--text-secondary);
  text-transform: uppercase; letter-spacing: 0.04em; }
input[type="search"] { width: 100%; padding: 7px 10px; border: 1px solid var(--baseline); border-radius: 6px;
  background: var(--surface-1); color: var(--text-primary); font: inherit; }
.legend { list-style: none; margin: 0; padding: 0; }
.legend li label { display: grid; grid-template-columns: 18px 16px 1fr auto; gap: 6px; align-items: center;
  padding: 3px 0; cursor: pointer; }
.legend .count, .muted { color: var(--text-secondary); font-variant-numeric: tabular-nums; }
.legend-actions { display: flex; gap: 12px; margin-top: 6px; }
.link-btn { border: 0; background: none; padding: 0; color: var(--accent); font: inherit; cursor: pointer; }
.option { display: flex; gap: 8px; align-items: center; padding: 3px 0; }
.option input[type="range"] { flex: 1; }
#details h3 { margin: 0 0 4px; font-size: 16px; }
#details .type-line { display: flex; gap: 6px; align-items: center; color: var(--text-secondary); margin-bottom: 8px; }
#details p { margin: 6px 0; }
#details h4 { margin: 14px 0 4px; font-size: 13px; }
#details ul { margin: 0; padding-left: 18px; }
#details li { margin: 3px 0; }
#details blockquote { margin: 6px 0; padding: 4px 0 4px 10px; border-left: 2px solid var(--baseline);
  color: var(--text-secondary); }
#details a { color: var(--accent); word-break: break-all; }
table { border-collapse: collapse; width: 100%; font-variant-numeric: tabular-nums; }
th, td { text-align: left; padding: 6px 10px; border-bottom: 1px solid var(--hairline); }
th { color: var(--text-secondary); font-weight: 600; cursor: pointer; user-select: none; white-space: nowrap; }
td.num, th.num { text-align: right; }
tbody tr { cursor: pointer; }
tbody tr:hover { background: var(--page); }
.type-cell { display: flex; gap: 6px; align-items: center; }
div.vis-tooltip { font: 13px system-ui, -apple-system, "Segoe UI", sans-serif !important;
  background: var(--surface-1) !important; color: var(--text-primary) !important;
  border: 1px solid var(--border) !important; border-radius: 6px !important; padding: 6px 8px !important;
  box-shadow: 0 2px 8px rgba(0,0,0,0.12) !important; }
@media (max-width: 860px) {
  .layout { grid-template-columns: 1fr; grid-template-rows: 60vh auto; }
  aside { border-left: 0; border-top: 1px solid var(--hairline); }
}
</style>
</head>
<body>
<div class="viz-root">
  <header>
    <h1>Graf znanja</h1>
    <p id="summary"></p>
  </header>
  <div class="layout">
    <div class="stage">
      <div class="tabs" role="tablist">
        <button role="tab" id="tab-graph" aria-selected="true">Graf</button>
        <button role="tab" id="tab-table" aria-selected="false">Tabela</button>
      </div>
      <div id="graph"></div>
      <div id="table-view"></div>
      <div id="empty">Nijedan entitet ne odgovara izabranim filterima.</div>
    </div>
    <aside>
      <section>
        <h2>Pretraga</h2>
        <input type="search" id="search" list="names" placeholder="Ime entiteta ili alias" autocomplete="off">
        <datalist id="names"></datalist>
      </section>
      <section>
        <h2>Tipovi entiteta</h2>
        <ul class="legend" id="legend"></ul>
        <div class="legend-actions">
          <button class="link-btn" id="types-all">Svi</button>
          <button class="link-btn" id="types-none">Nijedan</button>
        </div>
      </section>
      <section>
        <h2>Prikaz</h2>
        <label class="option"><input type="checkbox" id="hide-isolated" checked>
          <span>Sakrij entitete bez relacija <span class="muted" id="isolated-count"></span></span></label>
        <label class="option"><input type="checkbox" id="edge-labels">
          <span>Nazivi relacija na vezama</span></label>
        <label class="option"><span>Najmanje pominjanja</span>
          <input type="range" id="min-mentions" min="1" value="1"><span id="min-mentions-value">1</span></label>
      </section>
      <section>
        <h2>Detalji</h2>
        <div id="details"><p class="muted">Klikni na čvor ili vezu u grafu.</p></div>
      </section>
    </aside>
  </div>
</div>
<script id="graph-data" type="application/json">__DATA__</script>
<script>
(function () {
  "use strict";
  const DATA = JSON.parse(document.getElementById("graph-data").textContent);

  const SLOTS = {
    light: ["#257de0", "#f47230", "#00b894", "#f2a600", "#ee7fac", "#008a17", "#6a4ce2", "#ec4647"],
    dark:  ["#338ced", "#e76624", "#00a888", "#d28e05", "#e24d8b", "#0aac23", "#9887ef", "#eb6263"],
  };
  const OTHER = { light: "#8a8a8a", dark: "#7a7a7a" };
  const SHAPES = ["dot", "diamond", "square", "triangle", "triangleDown", "star", "hexagon", "dot"];

  const typeSlot = new Map();
  DATA.types.forEach((t, i) => typeSlot.set(t.name, i < DATA.maxSlots ? i : -1));
  const otherTypes = DATA.types.filter(t => typeSlot.get(t.name) === -1);

  const nodeById = new Map(DATA.nodes.map(n => [n.id, n]));
  const edgeById = new Map(DATA.edges.map(e => [e.id, e]));
  const adjacency = new Map(DATA.nodes.map(n => [n.id, new Set()]));
  DATA.edges.forEach(e => { adjacency.get(e.from).add(e.id); adjacency.get(e.to).add(e.id); });

  const state = {
    activeTypes: new Set(DATA.types.map(t => t.name)),
    hideIsolated: true,
    edgeLabels: DATA.edges.length <= 120,
    minMentions: 1,
    selected: null,
    sortKey: "mentions",
    sortDir: -1,
    view: "graph",
  };

  function isDark() {
    const stamp = document.documentElement.getAttribute("data-theme");
    if (stamp === "dark") return true;
    if (stamp === "light") return false;
    return window.matchMedia("(prefers-color-scheme: dark)").matches;
  }
  function css(name) {
    return getComputedStyle(document.querySelector(".viz-root")).getPropertyValue(name).trim();
  }
  function typeColor(type) {
    const mode = isDark() ? "dark" : "light";
    const slot = typeSlot.get(type);
    return slot >= 0 ? SLOTS[mode][slot] : OTHER[mode];
  }
  function typeShape(type) {
    const slot = typeSlot.get(type);
    return slot >= 0 ? SHAPES[slot] : "dot";
  }
  function nodeSize(n) { return Math.min(30, 7 + 3 * Math.sqrt(n.mentions)); }
  function fade(hex, alpha) {
    const v = parseInt(hex.slice(1), 16);
    return `rgba(${(v >> 16) & 255},${(v >> 8) & 255},${v & 255},${alpha})`;
  }

  // ---------- swatch (oblik + boja, isti kao u grafu) ----------
  function swatch(type, size) {
    const s = size || 14, c = typeColor(type), shape = typeShape(type), h = s / 2;
    const ns = "http://www.w3.org/2000/svg";
    const svg = document.createElementNS(ns, "svg");
    svg.setAttribute("width", s); svg.setAttribute("height", s); svg.setAttribute("viewBox", `0 0 ${s} ${s}`);
    svg.setAttribute("aria-hidden", "true");
    let el;
    const poly = pts => { el = document.createElementNS(ns, "polygon"); el.setAttribute("points", pts); };
    const r = h - 1;
    if (shape === "square") { el = document.createElementNS(ns, "rect"); el.setAttribute("x", 1.5); el.setAttribute("y", 1.5); el.setAttribute("width", s - 3); el.setAttribute("height", s - 3); el.setAttribute("rx", 1.5); }
    else if (shape === "diamond") poly(`${h},0.5 ${s - 0.5},${h} ${h},${s - 0.5} 0.5,${h}`);
    else if (shape === "triangle") poly(`${h},0.5 ${s - 0.5},${s - 1.5} 0.5,${s - 1.5}`);
    else if (shape === "triangleDown") poly(`0.5,1.5 ${s - 0.5},1.5 ${h},${s - 0.5}`);
    else if (shape === "hexagon") { const p = []; for (let i = 0; i < 6; i++) { const a = Math.PI / 3 * i; p.push(`${h + r * Math.cos(a)},${h + r * Math.sin(a)}`); } poly(p.join(" ")); }
    else if (shape === "star") { const p = []; for (let i = 0; i < 10; i++) { const a = -Math.PI / 2 + Math.PI / 5 * i, rr = i % 2 ? r * 0.45 : r; p.push(`${h + rr * Math.cos(a)},${h + rr * Math.sin(a)}`); } poly(p.join(" ")); }
    else { el = document.createElementNS(ns, "circle"); el.setAttribute("cx", h); el.setAttribute("cy", h); el.setAttribute("r", r - 0.5); }
    el.setAttribute("fill", c);
    svg.appendChild(el);
    return svg;
  }

  // ---------- vis DataSet ----------
  function nodeStyle(n, dimmed) {
    const c = typeColor(n.type), surface = css("--surface-1"), ink = css("--text-primary");
    const bg = dimmed ? fade(c, 0.15) : c;
    return {
      id: n.id, label: n.name, shape: typeShape(n.type), size: nodeSize(n),
      title: `${n.name} · ${n.type} · pominjanja: ${n.mentions}`,
      borderWidth: 2, borderWidthSelected: 3,
      color: { background: bg, border: surface, highlight: { background: c, border: ink }, hover: { background: c, border: ink } },
      font: { color: dimmed ? fade(rgbHex(ink), 0.25) : ink, size: 12, face: "system-ui, -apple-system, Segoe UI, sans-serif",
              strokeWidth: 3, strokeColor: surface },
    };
  }
  function rgbHex(v) { return v.startsWith("#") ? v : "#191919"; }
  function edgeStyle(e, dimmed, emphasized) {
    const base = css("--baseline"), ink = css("--text-primary"), secondary = css("--text-secondary");
    const color = emphasized ? ink : dimmed ? fade(rgbHex(base), 0.25) : base;
    const showLabel = (state.edgeLabels || emphasized) && !dimmed;
    return {
      id: e.id, from: e.from, to: e.to, label: e.predicate,
      title: e.count > 1 ? `${e.predicate} (×${e.count})` : e.predicate,
      width: 1 + Math.log2(e.count), arrows: { to: { enabled: true, scaleFactor: 0.5 } },
      color: { color, highlight: ink, hover: ink },
      font: { color: showLabel ? secondary : "rgba(0,0,0,0)", size: 10, face: "system-ui, -apple-system, Segoe UI, sans-serif",
              strokeWidth: showLabel ? 3 : 0, strokeColor: css("--surface-1"), align: "middle" },
      smooth: { type: "continuous" },
    };
  }

  const nodesDS = new vis.DataSet(DATA.nodes.map(n => nodeStyle(n, false)));
  const edgesDS = new vis.DataSet(DATA.edges.map(e => edgeStyle(e, false, false)));

  function nodeVisible(n) {
    return state.activeTypes.has(n.type) && n.mentions >= state.minMentions && !(state.hideIsolated && n.degree === 0);
  }
  const nodesView = new vis.DataView(nodesDS, { filter: item => nodeVisible(nodeById.get(item.id)) });
  const edgesView = new vis.DataView(edgesDS, {
    filter: item => nodeVisible(nodeById.get(item.from)) && nodeVisible(nodeById.get(item.to)),
  });

  const network = new vis.Network(document.getElementById("graph"), { nodes: nodesView, edges: edgesView }, {
    physics: {
      solver: "forceAtlas2Based",
      forceAtlas2Based: { gravitationalConstant: -60, springLength: 120, springConstant: 0.05, avoidOverlap: 0.4 },
      stabilization: { iterations: 400, fit: true },
    },
    interaction: { hover: true, tooltipDelay: 120, navigationButtons: false, keyboard: false },
    nodes: { shadow: false },
    edges: { selectionWidth: 1 },
  });

  // ---------- selekcija i isticanje okoline ----------
  function applyEmphasis() {
    const sel = state.selected;
    let keepNodes = null, keepEdges = null;
    if (sel && sel.kind === "node") {
      keepEdges = adjacency.get(sel.id) || new Set();
      keepNodes = new Set([sel.id]);
      keepEdges.forEach(id => { const e = edgeById.get(id); keepNodes.add(e.from); keepNodes.add(e.to); });
    } else if (sel && sel.kind === "edge") {
      const e = edgeById.get(sel.id);
      keepEdges = new Set([sel.id]); keepNodes = new Set([e.from, e.to]);
    }
    nodesDS.update(DATA.nodes.map(n => nodeStyle(n, keepNodes ? !keepNodes.has(n.id) : false)));
    edgesDS.update(DATA.edges.map(e => edgeStyle(e, keepEdges ? !keepEdges.has(e.id) : false, keepEdges ? keepEdges.has(e.id) : false)));
  }

  function selectNode(id, focus) {
    const n = nodeById.get(id);
    if (!n) return;
    let changed = false;
    if (!state.activeTypes.has(n.type)) { state.activeTypes.add(n.type); changed = true; }
    if (n.mentions < state.minMentions) { state.minMentions = 1; changed = true; }
    if (state.hideIsolated && n.degree === 0) { state.hideIsolated = false; changed = true; }
    if (changed) { syncControls(); refresh(); }
    state.selected = { kind: "node", id };
    applyEmphasis();
    showNodeDetails(n);
    if (state.view !== "graph") setView("graph");
    network.selectNodes([id]);
    if (focus) network.focus(id, { scale: 1.1, animation: { duration: 500, easingFunction: "easeInOutQuad" } });
  }
  function clearSelection() {
    state.selected = null;
    applyEmphasis();
    const d = document.getElementById("details");
    d.replaceChildren(text("p", "Klikni na čvor ili vezu u grafu.", "muted"));
  }

  network.on("click", params => {
    if (params.nodes.length) selectNode(params.nodes[0], false);
    else if (params.edges.length) {
      state.selected = { kind: "edge", id: params.edges[0] };
      applyEmphasis();
      showEdgeDetails(edgeById.get(params.edges[0]));
    } else clearSelection();
  });

  // ---------- detalji ----------
  function text(tag, value, cls) {
    const el = document.createElement(tag);
    el.textContent = value;
    if (cls) el.className = cls;
    return el;
  }
  function pageLink(idx) {
    const p = DATA.pages[idx];
    if (!p || !p.url) return text("span", "(nepoznat izvor)", "muted");
    const a = document.createElement("a");
    a.href = p.url; a.target = "_blank"; a.rel = "noopener noreferrer";
    a.textContent = p.title || p.url;
    a.title = p.url;
    return a;
  }
  function nodeButton(id) {
    const n = nodeById.get(id);
    const b = text("button", n.name, "link-btn");
    b.addEventListener("click", () => selectNode(id, true));
    return b;
  }
  function evidenceList(container, items) {
    items.forEach(ev => {
      const q = text("blockquote", ev.text);
      q.appendChild(document.createElement("br"));
      q.appendChild(pageLink(ev.page));
      container.appendChild(q);
    });
  }

  function showNodeDetails(n) {
    const d = document.getElementById("details");
    d.replaceChildren();
    d.appendChild(text("h3", n.name));
    const tl = document.createElement("div"); tl.className = "type-line";
    tl.appendChild(swatch(n.type)); tl.appendChild(text("span", n.type));
    d.appendChild(tl);
    d.appendChild(text("p", `Chunk-ovi: ${n.mentions} · Stranice: ${n.pages.length} · Relacije: ${n.degree}`, "muted"));
    if (n.aliases.length) d.appendChild(text("p", "Aliasi: " + n.aliases.join(", ")));
    if (n.description) d.appendChild(text("p", n.description));

    const out = [], inc = [];
    (adjacency.get(n.id) || []).forEach(id => { const e = edgeById.get(id); (e.from === n.id ? out : inc).push(e); });
    if (out.length || inc.length) {
      d.appendChild(text("h4", "Relacije"));
      const ul = document.createElement("ul");
      out.forEach(e => {
        const li = document.createElement("li");
        li.append(text("span", `${e.predicate} → `, "muted"), nodeButton(e.to));
        ul.appendChild(li);
      });
      inc.forEach(e => {
        const li = document.createElement("li");
        li.append(nodeButton(e.from), text("span", ` → ${e.predicate}`, "muted"));
        ul.appendChild(li);
      });
      d.appendChild(ul);
    }
    if (n.evidence.length) { d.appendChild(text("h4", "Dokazi iz teksta")); evidenceList(d, n.evidence); }
    if (n.pages.length) {
      d.appendChild(text("h4", "Izvori"));
      const ul = document.createElement("ul");
      n.pages.slice(0, 10).forEach(idx => { const li = document.createElement("li"); li.appendChild(pageLink(idx)); ul.appendChild(li); });
      d.appendChild(ul);
      if (n.pages.length > 10) d.appendChild(text("p", `i još ${n.pages.length - 10}`, "muted"));
    }
  }

  function showEdgeDetails(e) {
    const d = document.getElementById("details");
    d.replaceChildren();
    const h = document.createElement("h3");
    h.append(nodeButton(e.from), text("span", ` → ${e.predicate} → `), nodeButton(e.to));
    d.appendChild(h);
    if (e.count > 1) d.appendChild(text("p", `Broj izvlačenja: ${e.count}`, "muted"));
    if (e.evidence.length) { d.appendChild(text("h4", "Dokazi iz teksta")); evidenceList(d, e.evidence); }
  }

  // ---------- legenda, filteri ----------
  function buildLegend() {
    const ul = document.getElementById("legend");
    ul.replaceChildren();
    const rows = DATA.types.filter(t => typeSlot.get(t.name) >= 0).map(t => ({ label: t.name, types: [t.name], count: t.count }));
    if (otherTypes.length) rows.push({
      label: "Ostali tipovi", types: otherTypes.map(t => t.name),
      count: otherTypes.reduce((s, t) => s + t.count, 0),
    });
    rows.forEach(row => {
      const li = document.createElement("li");
      const label = document.createElement("label");
      const cb = document.createElement("input");
      cb.type = "checkbox"; cb.checked = row.types.every(t => state.activeTypes.has(t));
      cb.addEventListener("change", () => {
        row.types.forEach(t => cb.checked ? state.activeTypes.add(t) : state.activeTypes.delete(t));
        refresh();
      });
      label.append(cb, swatch(row.types[0]), text("span", row.label), text("span", row.count, "count"));
      if (row.types.length > 1) label.title = row.types.join(", ");
      li.appendChild(label); ul.appendChild(li);
    });
  }

  const maxMentions = Math.max(1, ...DATA.nodes.map(n => n.mentions));
  const slider = document.getElementById("min-mentions");
  slider.max = Math.min(maxMentions, 25);

  function syncControls() {
    document.getElementById("hide-isolated").checked = state.hideIsolated;
    document.getElementById("edge-labels").checked = state.edgeLabels;
    slider.value = state.minMentions;
    document.getElementById("min-mentions-value").textContent = state.minMentions;
    buildLegend();
  }

  function refresh() {
    nodesView.refresh(); edgesView.refresh();
    const visible = nodesView.length;
    document.getElementById("empty").style.display = visible ? "none" : "flex";
    if (state.view === "table") renderTable();
  }

  document.getElementById("types-all").addEventListener("click", () => {
    DATA.types.forEach(t => state.activeTypes.add(t.name)); buildLegend(); refresh();
  });
  document.getElementById("types-none").addEventListener("click", () => {
    state.activeTypes.clear(); buildLegend(); refresh();
  });
  document.getElementById("hide-isolated").addEventListener("change", ev => { state.hideIsolated = ev.target.checked; refresh(); });
  document.getElementById("edge-labels").addEventListener("change", ev => { state.edgeLabels = ev.target.checked; applyEmphasis(); });
  slider.addEventListener("input", ev => {
    state.minMentions = Number(ev.target.value);
    document.getElementById("min-mentions-value").textContent = state.minMentions;
    refresh();
  });

  // ---------- pretraga ----------
  const nameIndex = new Map();
  DATA.nodes.forEach(n => {
    [n.name, ...n.aliases].forEach(v => { const k = v.normalize("NFKC").toLowerCase(); if (!nameIndex.has(k)) nameIndex.set(k, n.id); });
  });
  const datalist = document.getElementById("names");
  DATA.nodes.slice().sort((a, b) => b.mentions - a.mentions).forEach(n => {
    const o = document.createElement("option"); o.value = n.name; datalist.appendChild(o);
  });
  const search = document.getElementById("search");
  function runSearch() {
    const q = search.value.trim().normalize("NFKC").toLowerCase();
    if (!q) return;
    let id = nameIndex.get(q);
    if (!id) {
      const hit = DATA.nodes.filter(n => n.name.toLowerCase().includes(q) || n.aliases.some(a => a.toLowerCase().includes(q)))
        .sort((a, b) => b.mentions - a.mentions)[0];
      id = hit && hit.id;
    }
    if (id) selectNode(id, true);
  }
  search.addEventListener("change", runSearch);
  search.addEventListener("keydown", ev => { if (ev.key === "Enter") runSearch(); });
  search.addEventListener("input", () => { if (state.view === "table") renderTable(); });

  // ---------- tabela ----------
  const COLUMNS = [
    { key: "name", label: "Entitet" }, { key: "type", label: "Tip" },
    { key: "mentions", label: "Pominjanja", num: true }, { key: "degree", label: "Relacije", num: true },
    { key: "pagesCount", label: "Stranice", num: true },
  ];
  function renderTable() {
    const q = search.value.trim().toLowerCase();
    const rows = DATA.nodes
      .filter(n => nodeVisible(n))
      .filter(n => !q || n.name.toLowerCase().includes(q) || n.aliases.some(a => a.toLowerCase().includes(q)))
      .map(n => Object.assign({ pagesCount: n.pages.length }, n));
    rows.sort((a, b) => {
      const x = a[state.sortKey], y = b[state.sortKey];
      return (typeof x === "number" ? x - y : String(x).localeCompare(String(y), "sr")) * state.sortDir;
    });
    const table = document.createElement("table");
    const thead = document.createElement("thead"), tr = document.createElement("tr");
    COLUMNS.forEach(c => {
      const th = text("th", c.label + (state.sortKey === c.key ? (state.sortDir > 0 ? " ↑" : " ↓") : ""), c.num ? "num" : "");
      th.addEventListener("click", () => {
        state.sortDir = state.sortKey === c.key ? -state.sortDir : (c.num ? -1 : 1);
        state.sortKey = c.key; renderTable();
      });
      tr.appendChild(th);
    });
    thead.appendChild(tr); table.appendChild(thead);
    const tbody = document.createElement("tbody");
    rows.forEach(n => {
      const r = document.createElement("tr");
      r.appendChild(text("td", n.name));
      const td = document.createElement("td"), cell = document.createElement("span");
      cell.className = "type-cell"; cell.append(swatch(n.type, 12), text("span", n.type)); td.appendChild(cell);
      r.appendChild(td);
      r.appendChild(text("td", n.mentions, "num"));
      r.appendChild(text("td", n.degree, "num"));
      r.appendChild(text("td", n.pagesCount, "num"));
      r.addEventListener("click", () => selectNode(n.id, true));
      tbody.appendChild(r);
    });
    table.appendChild(tbody);
    const tv = document.getElementById("table-view");
    tv.replaceChildren(table);
    if (!rows.length) tv.appendChild(text("p", "Nema redova za izabrane filtere.", "muted"));
  }
  function setView(view) {
    state.view = view;
    document.getElementById("tab-graph").setAttribute("aria-selected", view === "graph");
    document.getElementById("tab-table").setAttribute("aria-selected", view === "table");
    document.getElementById("graph").style.visibility = view === "graph" ? "visible" : "hidden";
    document.getElementById("table-view").style.display = view === "table" ? "block" : "none";
    if (view === "table") renderTable();
  }
  document.getElementById("tab-graph").addEventListener("click", () => setView("graph"));
  document.getElementById("tab-table").addEventListener("click", () => setView("table"));

  // ---------- zaglavlje ----------
  const m = DATA.meta;
  const isolated = DATA.nodes.filter(n => n.degree === 0).length;
  document.getElementById("isolated-count").textContent = `(${isolated})`;
  let summary = `${m.source} · Entiteti: ${DATA.nodes.length} · Relacije: ${DATA.edges.length} · ` +
    `Chunk-ovi: ${m.chunks} · Stranice: ${m.pages}`;
  if (m.relations_dropped) summary += ` · Odbačene relacije: ${m.relations_dropped} od ${m.relations_raw} (krajnji entitet nije pronađen)`;
  if (m.relations_via_alias) summary += ` · Povezane preko aliasa: ${m.relations_via_alias}`;
  document.getElementById("summary").textContent = summary;

  // ---------- tema ----------
  const mq = window.matchMedia("(prefers-color-scheme: dark)");
  const onTheme = () => { applyEmphasis(); buildLegend(); if (state.view === "table") renderTable(); };
  if (mq.addEventListener) mq.addEventListener("change", onTheme);
  new MutationObserver(onTheme).observe(document.documentElement, { attributes: true, attributeFilter: ["data-theme"] });

  syncControls();
  applyEmphasis();
  refresh();
})();
</script>
</body>
</html>
"""


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("extractions", type=Path, help="putanja do extractions JSONL fajla")
    parser.add_argument("-o", "--out", type=Path, default=Path("graph.html"), help="izlazni HTML fajl")
    parser.add_argument("--max-nodes", type=int, default=None,
                        help="zadrži samo N najčešće pominjanih entiteta (za veće skupove)")
    parser.add_argument("--vis-js", type=Path, default=None,
                        help="lokalni vis-network.min.js koji se ugrađuje u HTML (za rad bez interneta)")
    args = parser.parse_args()
    logging.basicConfig(level=logging.INFO, format="%(levelname)s: %(message)s")

    graph = build_graph(args.extractions, args.max_nodes)
    args.out.write_text(render_html(graph, args.vis_js), encoding="utf-8")

    m = graph["meta"]
    isolated = sum(1 for n in graph["nodes"] if n["degree"] == 0)
    print(f"Chunk-ova: {m['chunks']}, stranica: {m['pages']}")
    print(f"Entiteta: {len(graph['nodes'])} (bez relacija: {isolated}), tipova: {len(graph['types'])}")
    print(f"Relacija u fajlu: {m['relations_raw']}, u grafu (posle spajanja duplikata): {len(graph['edges'])}")
    print(f"Odbačeno relacija: {m['relations_dropped']}, povezano preko aliasa: {m['relations_via_alias']}")
    print(f"HTML: {args.out.resolve()}")


if __name__ == "__main__":
    main()