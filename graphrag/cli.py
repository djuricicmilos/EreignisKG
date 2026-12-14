"""Ulazna tačka GraphRAG sloja.

  python -m graphrag.cli index --embedder tfidf          # izgradi indeks
  python -m graphrag.cli ask "Kako se Ereignis prevodi?"  # pitanje
  python -m graphrag.cli ask "..." --mode graph           # samo graf
  python -m graphrag.cli eval questions.json -k 5         # metrike

Pokreće se iz knowledge_graph/. Ako je postavljen EKG_SPARQL, graf se
čita preko endpointa; inače se lokalno učitava ereignis_kg.ttl.
"""
from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

from . import config
from .answer import make_answer_fn
from .evaluate import evaluate
from .index import EMBEDDERS, PassageIndex
from .retrieve import MODES, Retriever


def cmd_index(args):
    idx = PassageIndex.build(embedder_name=args.embedder, limit=args.limit)
    idx.save()


def cmd_ask(args):
    r = Retriever(load_prov=args.evidence)
    ctx = r.retrieve(args.question, mode=args.mode)

    if args.context_only:
        print(ctx.render())
        return

    answer_fn = make_answer_fn()
    print(answer_fn(ctx))
    print("\n--- izvori ---")
    for s in ctx.sources:
        print(f"[{s.n}] {s.url or '(bez URL-a)'}")


def cmd_eval(args):
    questions = json.loads(args.questions.read_text(encoding="utf-8"))
    r = Retriever(load_prov=args.evidence)
    print(json.dumps(evaluate(questions, r, args.k), ensure_ascii=False, indent=2))


def main(argv=None):
    ap = argparse.ArgumentParser(
        prog="graphrag",
        description=__doc__,
        formatter_class=argparse.RawDescriptionHelpFormatter,
    )
    ap.add_argument(
        "--evidence",
        action="store_true",
        help="učitaj i graf porekla (lokalno je skupo: 5,18M trojki; "
        "preko EKG_SPARQL je besplatno)",
    )
    sub = ap.add_subparsers(dest="cmd", required=True)

    p = sub.add_parser("index", help="izgradi vektorski indeks nad pages.jsonl")
    p.add_argument("--embedder", choices=sorted(EMBEDDERS), default="tfidf")
    p.add_argument("--limit", type=int, default=None, help="samo prvih N dokumenata")
    p.set_defaults(fn=cmd_index)

    p = sub.add_parser("ask", help="postavi pitanje")
    p.add_argument("question")
    p.add_argument("--mode", choices=MODES, default="hybrid")
    p.add_argument("--context-only", action="store_true", help="ispiši samo kontekst")
    p.set_defaults(fn=cmd_ask)

    p = sub.add_parser("eval", help="Recall@K i MRR po režimima")
    p.add_argument("questions", type=Path)
    p.add_argument("-k", type=int, default=5)
    p.set_defaults(fn=cmd_eval)

    args = ap.parse_args(argv)
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    args.fn(args)


if __name__ == "__main__":
    main()
