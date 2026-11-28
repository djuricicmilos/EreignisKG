"""Interaktivna vizuelizacija grafa znanja – samostalni HTML fajlovi (rade bez interneta).

    python visualize.py            # outputs/viz/ereignis_kg.html   – podgrafovi, atributi, citati (vis-network)
                                   # outputs/viz/ereignis_full.html – CEO graf, WebGL (sigma.js + ForceAtlas2)
                                   # outputs/viz/ereignis_kg.gexf   – ceo graf za Gephi
    python visualize.py --open     # i otvori oba u pregledaču

Preduslov: python build_rdf.py (ili bar --no-provenance) i python run_extract.py merge.
"""
import argparse
import json
import sys
import time
import webbrowser
from pathlib import Path

from ekg import config
from ekg.viz_data import build_viz_data, encode

if hasattr(sys.stdout, "reconfigure"):
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")

TEMPLATE = Path(__file__).parent / "ekg" / "viz_template.html"
FULL_TEMPLATE = Path(__file__).parent / "ekg" / "viz_full_template.html"
LIB = Path(__file__).parent / "ekg" / "vendor" / "kglib.min.js"
COLORS = {"Concept": "#d85a30", "Term": "#1d9e75", "TermRendering": "#7f77dd", "Person": "#d4537e",
          "GAVolume": "#185fa5", "Translation": "#378add", "Publication": "#5f8fbf", "ResearchWork": "#639922",
          "Paper": "#97c459", "Lexicon": "#3b6d11", "LexiconEntry": "#ba7517", "Work": "#0c447c",
          "WorkTranslation": "#85b7eb", "WebPage": "#b4b2a9", "PageCorrespondence": "#d3d1c7"}


def full_data(data: dict) -> dict:
    """Lak oblik za ceo graf: bez atributa i citata, bez izvedenih (agregiranih) veza."""
    return {"types": data["types"], "preds": data["preds"],
            "nodes": [[n[2], n[1]] for n in data["nodes"]],
            "edges": [[e[0], e[1], e[2]] for e in data["edges"] if not e[5]]}


def write_gexf(data: dict, path: Path):
    """GEXF 1.3 za Gephi: tip entiteta kao atribut + boja; naziv veze kao label."""
    from xml.sax.saxutils import quoteattr
    types, preds = data["types"], data["preds"]
    with open(path, "w", encoding="utf-8") as fh:
        fh.write('<?xml version="1.0" encoding="UTF-8"?>\n<gexf xmlns="http://gexf.net/1.3" '
                 'xmlns:viz="http://gexf.net/1.3/viz" version="1.3">\n<graph defaultedgetype="directed">\n'
                 '<attributes class="node"><attribute id="type" title="type" type="string"/>'
                 '<attribute id="uri" title="uri" type="string"/></attributes>\n<nodes>\n')
        for i, n in enumerate(data["nodes"]):
            t = types[n[1]]
            c = COLORS.get(t, "#888888").lstrip("#")
            r, g, b = int(c[0:2], 16), int(c[2:4], 16), int(c[4:6], 16)
            fh.write(f'<node id="{i}" label={quoteattr(n[2])}><attvalues><attvalue for="type" value="{t}"/>'
                     f'<attvalue for="uri" value={quoteattr(n[0])}/></attvalues>'
                     f'<viz:color r="{r}" g="{g}" b="{b}"/></node>\n')
        fh.write("</nodes>\n<edges>\n")
        k = 0
        for e in data["edges"]:
            if e[5]:
                continue
            fh.write(f'<edge id="{k}" source="{e[0]}" target="{e[1]}" label={quoteattr(preds[e[2]][1])}/>\n')
            k += 1
        fh.write("</edges>\n</graph>\n</gexf>\n")


def vis_js() -> str:
    """vis-network iz pyvis paketa (lokalno, bez CDN-a)."""
    import pyvis
    p = Path(pyvis.__file__).parent / "lib" / "vis-9.1.2" / "vis-network.min.js"
    return p.read_text(encoding="utf-8")


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--open", action="store_true")
    ap.add_argument("--out", type=Path, default=config.OUT_DIR / "viz" / "ereignis_kg.html")
    args = ap.parse_args()
    t0 = time.time()
    print("Čitam RDF graf i pripremam podatke …")
    data = build_viz_data()
    html = TEMPLATE.read_text(encoding="utf-8")
    html = html.replace("/*__VIS__*/", vis_js()).replace("/*__DATA__*/", encode(data))
    args.out.parent.mkdir(parents=True, exist_ok=True)
    args.out.write_text(html, encoding="utf-8")
    full = args.out.with_name("ereignis_full.html")
    full.write_text(FULL_TEMPLATE.read_text(encoding="utf-8")
                    .replace("/*__LIB__*/", LIB.read_text(encoding="utf-8"))
                    .replace("/*__DATA__*/", encode(full_data(data))), encoding="utf-8")
    gexf = args.out.with_name("ereignis_kg.gexf")
    write_gexf(data, gexf)
    print(json.dumps(data["meta"], ensure_ascii=False, indent=1))
    print(f"Gotovo za {time.time() - t0:.0f} s")
    for p in (args.out, full, gexf):
        print(f"  {p} ({p.stat().st_size / 1e6:.1f} MB)")
    if args.open:
        webbrowser.open(full.resolve().as_uri())
        webbrowser.open(args.out.resolve().as_uri())


if __name__ == "__main__":
    main()
