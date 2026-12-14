
"""Ulazna tačka GraphRAG sloja.

  python -m graphrag.cli index --embedder tfidf
  python -m graphrag.cli ask "Kako se Ereignis prevodi?"
  python -m graphrag.cli ask "..." --mode graph
  python -m graphrag.cli eval questions.json -k 5

Global Search:

  python -m graphrag.cli community-index
  python -m graphrag.cli community-index --test --offline
  python -m graphrag.cli ask "What is Ereignis?" --mode global
  python -m graphrag.cli ask "What is Ereignis?" --mode global --top-k 5 --offline

Pokreće se iz korenskog direktorijuma EreignisKG/.

Ako je postavljen EKG_SPARQL, graf se čita preko endpointa;
inače se lokalno učitava ereignis_kg.ttl.

Global Search koristi prethodno generisane embedding vektore
Community Reports i ne zahteva učitavanje RDF grafa niti LLM API.
"""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

from .answer import make_answer_fn
from .evaluate import evaluate
from .index import EMBEDDERS, PassageIndex
from .retrieve import MODES, Retriever


# ---------------------------------------------------------------------
# Izgradnja vektorskog indeksa tekstualnih pasusa
# ---------------------------------------------------------------------

def cmd_index(args):
    idx = PassageIndex.build(
        embedder_name=args.embedder,
        limit=args.limit,
    )
    idx.save()


# ---------------------------------------------------------------------
# Izgradnja embedding indeksa Community Reports
# ---------------------------------------------------------------------

def cmd_community_index(args):
    from .community_index import build_index

    build_index(
        test=args.test,
        offline=args.offline,
    )


# ---------------------------------------------------------------------
# Global Search
# ---------------------------------------------------------------------

def cmd_global_search(args):
    from .global_search import GlobalSearch

    searcher = GlobalSearch(
        offline=args.offline,
    )

    results = searcher.search(
        query=args.question,
        k=args.top_k,
        level=args.level,
    )

    print(
        json.dumps(
            results,
            ensure_ascii=False,
            indent=2,
        )
    )


# ---------------------------------------------------------------------
# Obrada korisničkog pitanja
# ---------------------------------------------------------------------

def cmd_ask(args):

    # Global Search ne zahteva postojeći Retriever,
    # RDF graf, provenance graf niti LLM API.
    if args.mode == "global":

        if args.evidence:
            raise SystemExit(
                "--evidence is not supported in global mode."
            )

        cmd_global_search(args)
        return

    # Postojeći režimi: hybrid, graph i vector.
    r = Retriever(load_prov=args.evidence)

    ctx = r.retrieve(
        args.question,
        mode=args.mode,
    )

    if args.context_only:
        print(ctx.render())
        return

    answer_fn = make_answer_fn()

    print(answer_fn(ctx))

    print("\n--- izvori ---")

    for s in ctx.sources:
        print(f"[{s.n}] {s.url or '(bez URL-a)'}")


# ---------------------------------------------------------------------
# Evaluacija postojećih režima pretrage
# ---------------------------------------------------------------------

def cmd_eval(args):
    questions = json.loads(
        args.questions.read_text(encoding="utf-8")
    )

    r = Retriever(load_prov=args.evidence)

    print(
        json.dumps(
            evaluate(questions, r, args.k),
            ensure_ascii=False,
            indent=2,
        )
    )


# ---------------------------------------------------------------------
# Command Line Interface
# ---------------------------------------------------------------------

def main(argv=None):

    ap = argparse.ArgumentParser(
        prog="graphrag",
        description=__doc__,
        formatter_class=argparse.RawDescriptionHelpFormatter,
    )

    ap.add_argument(
        "--evidence",
        action="store_true",
        help=(
            "učitaj i graf porekla "
            "(lokalno je skupo: 5,18M trojki; "
            "preko EKG_SPARQL je besplatno)"
        ),
    )

    sub = ap.add_subparsers(
        dest="cmd",
        required=True,
    )

    # -------------------------------------------------------------
    # Komanda: index
    # -------------------------------------------------------------

    p = sub.add_parser(
        "index",
        help="izgradi vektorski indeks nad pages.jsonl",
    )

    p.add_argument(
        "--embedder",
        choices=sorted(EMBEDDERS),
        default="tfidf",
    )

    p.add_argument(
        "--limit",
        type=int,
        default=None,
        help="samo prvih N dokumenata",
    )

    p.set_defaults(fn=cmd_index)

    # -------------------------------------------------------------
    # Komanda: community-index
    # -------------------------------------------------------------

    p = sub.add_parser(
        "community-index",
        help="izgradi embedding indeks Community Reports",
    )

    p.add_argument(
        "--test",
        action="store_true",
        help="izgradi odvojeni testni indeks nad tri izveštaja",
    )

    p.add_argument(
        "--offline",
        action="store_true",
        help="koristi lokalno sačuvan embedding model",
    )

    p.set_defaults(fn=cmd_community_index)

    # -------------------------------------------------------------
    # Komanda: ask
    # -------------------------------------------------------------

    p = sub.add_parser(
        "ask",
        help="postavi korisničko pitanje",
    )

    p.add_argument(
        "question",
        help="tekst korisničkog pitanja",
    )

    p.add_argument(
        "--mode",
        choices=(*MODES, "global"),
        default="hybrid",
        help="režim pretrage",
    )

    p.add_argument(
        "--context-only",
        action="store_true",
        help=(
            "ispiši samo kontekst; "
            "globalni režim uvek vraća samo izveštaje"
        ),
    )

    p.add_argument(
        "--top-k",
        type=int,
        default=5,
        help="broj relevantnih zajednica za Global Search",
    )

    p.add_argument(
        "--level",
        choices=["all", "coarse", "fine"],
        default="all",
        help="nivo zajednica za Global Search",
    )

    p.add_argument(
        "--offline",
        action="store_true",
        help="koristi lokalni embedding model za Global Search",
    )

    p.set_defaults(fn=cmd_ask)

    # -------------------------------------------------------------
    # Komanda: eval
    # -------------------------------------------------------------

    p = sub.add_parser(
        "eval",
        help="Recall@K i MRR za postojeće režime pretrage",
    )

    p.add_argument(
        "questions",
        type=Path,
    )

    p.add_argument(
        "-k",
        type=int,
        default=5,
    )

    p.set_defaults(fn=cmd_eval)

    # -------------------------------------------------------------
    # Izvršavanje izabrane komande
    # -------------------------------------------------------------

    args = ap.parse_args(argv)

    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(
            encoding="utf-8",
            errors="replace",
        )

    args.fn(args)


if __name__ == "__main__":
    main()
