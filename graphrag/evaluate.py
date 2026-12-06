"""Evaluacija retrievala: Recall@K i MRR, po režimima.

Set pitanja je JSON lista:

  [
    {
      "q": "Kako se Ereignis prevodi na engleski?",
      "relevant": ["https://www.beyng.com/pages/en/.../x.html"]
    }
  ]

`relevant` su URL-ovi stranica koje odgovor mora da dotakne. Oni se
porede sa Context.urls. Vidi questions.example.json.

OGRANIČENJE: ovo meri retrieval, ne tačnost odgovora. Za tačnost treba
odvojena provera (ručna ili LLM-as-judge) -- nije deo skeleta.
"""
from __future__ import annotations

import argparse
import json
from pathlib import Path

from .retrieve import MODES, Retriever


def recall_at_k(found: list[str], relevant: list[str], k: int) -> float:
    if not relevant:
        return 0.0
    hit = sum(1 for r in relevant if r in found[:k])
    return hit / len(relevant)


def mrr(found: list[str], relevant: list[str]) -> float:
    for i, u in enumerate(found, 1):
        if u in relevant:
            return 1.0 / i
    return 0.0


def evaluate(questions: list[dict], retriever: Retriever, k: int = 5) -> dict:
    report = {}
    for mode in MODES:
        rec, rr = [], []
        for item in questions:
            ctx = retriever.retrieve(item["q"], mode=mode)
            urls = ctx.urls
            rec.append(recall_at_k(urls, item.get("relevant", []), k))
            rr.append(mrr(urls, item.get("relevant", [])))
        report[mode] = {
            f"recall@{k}": round(sum(rec) / max(len(rec), 1), 3),
            "mrr": round(sum(rr) / max(len(rr), 1), 3),
            "n": len(questions),
        }
    # TODO: baseline "site search" nad beyng.com, da se vidi šta graf dodaje
    report["baseline:site_search"] = None
    return report


def main():
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("questions", type=Path)
    ap.add_argument("-k", type=int, default=5)
    args = ap.parse_args()

    questions = json.loads(args.questions.read_text(encoding="utf-8"))
    r = Retriever()
    print(json.dumps(evaluate(questions, r, args.k), ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
