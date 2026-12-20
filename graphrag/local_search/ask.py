"""Pitanje -> graf znanja -> odgovor sa izvorima.

  uv run python -m graphrag.local_search.ask "What is Ereignis?"
  uv run python -m graphrag.local_search.ask --prompt-only "What is Ereignis?"

`--prompt-only` ne poziva model: ispisuje uputstvo i kontekst koje bi model
dobio, da se mogu nalepiti u Claude aplikaciju (ne traži API ključ).
"""
import argparse
import os
import sys
import time

from graphrag.local_search.answer import SYSTEM_PROMPT, AnswerGenerator
from graphrag.local_search.retrieval.pipeline import build_pipeline


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("question", nargs="+")
    ap.add_argument("--prompt-only", action="store_true")
    args = ap.parse_args()
    question = " ".join(args.question).strip()

    if not args.prompt_only and not os.getenv("ANTHROPIC_API_KEY"):
        sys.exit(
            "Nedostaje ANTHROPIC_API_KEY (u ovom prozoru: set ANTHROPIC_API_KEY=...). "
            "Bez ključa koristi --prompt-only."
        )

    with build_pipeline("hybrid", load_prov=False) as p:
        t = time.time()
        result = p.search(question)
        if args.prompt_only:
            print(SYSTEM_PROMPT)
            print("-" * 70)
            print(AnswerGenerator.user_message(question, result.context))
            return
        answer = AnswerGenerator().answer(question, result)
        print(answer.render())
        print(f"\n[{time.time() - t:.1f}s, relacija: {len(result.relationships)}, izvora u odgovoru: {len(answer.cited)}]")


if __name__ == "__main__":
    main()