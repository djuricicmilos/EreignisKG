"""Sastavljanje odgovora Claude-om, sa obaveznim citatima.

Model je isti kao u ekg/config.py (claude-sonnet-5-5), ključ se čita iz
.env kao i u ostatku projekta. Bez ključa lanac radi preko
retrieve.extractive_answer.
"""
from __future__ import annotations

import os

from . import config
from .retrieve import Context, extractive_answer

SYSTEM = """Ti odgovaraš na pitanja o Hajdegerovim tekstovima isključivo na osnovu datog konteksta.

Pravila:
1. Koristi SAMO tvrdnje iz konteksta. Ako kontekst ne sadrži odgovor, reci to otvoreno.
2. Svaku tvrdnju označi brojem izvora u obliku [n]. Bez izvora nema tvrdnje.
3. Izvori označeni sa (graf) su proverene činjenice iz grafa znanja i imaju prednost
   nad izvorima označenim sa (tekst), koji su neobrađeni odlomci.
4. Kada izvor nosi doslovni dokaz, navedi ga pod navodnicima.
5. Nemački, starogrčki i latinski izrazi se NE prevode u tvom tekstu i pišu se u
   originalu. Prevod se navodi samo ako ga kontekst izričito daje, uz prevodioca.
6. Ne poistovećuj različite izvorne izraze (Sein i Seyn nisu isto, Ereignis i
   Er-eignis nisu isto), čak ni kada im je prevod isti.
7. Odgovaraj na jeziku pitanja."""

USER = """Kontekst:
{context}

Pitanje: {question}"""


def make_answer_fn(model: str = None, max_tokens: int = None):
    """Vraća funkciju Context -> str. Ako nema ANTHROPIC_API_KEY,
    vraća ekstraktivni stub, pa lanac ostaje testiran i bez API-ja."""
    try:
        from dotenv import load_dotenv

        load_dotenv()
    except ImportError:
        pass

    if not os.getenv("ANTHROPIC_API_KEY"):
        return extractive_answer

    from anthropic import Anthropic

    client = Anthropic()
    model = model or config.LLM_MODEL
    max_tokens = max_tokens or config.LLM_MAX_TOKENS

    def answer_fn(ctx: Context) -> str:
        if not ctx.sources:
            return "Nema podataka u grafu ni u korpusu za ovo pitanje."
        msg = client.messages.create(
            model=model,
            max_tokens=max_tokens,
            system=SYSTEM,
            messages=[
                {
                    "role": "user",
                    "content": USER.format(
                        context=ctx.render(), question=ctx.question
                    ),
                }
            ],
        )
        return "".join(b.text for b in msg.content if b.type == "text")

    return answer_fn
