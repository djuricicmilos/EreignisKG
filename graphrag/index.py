"""Vektorski indeks nad tekstom stranica.

Tekst NIJE u RDF grafu -- on je u `data/all/pages.jsonl` (polja: url,
page_type, title, headings, text, n_chars; za PDF-ove su stranice u
`text` razdvojene znakom \\f). Zato se ovaj indeks gradi iz jsonl-a, a
sa grafom se spaja preko IRI-ja stranice: graph.page_iri(url).

Dva embedera iza istog protokola:

  TfidfEmbedder               leksički, scikit-learn, retko-matrični --
                              radi odmah i staje u memoriju
  SentenceTransformerEmbedder semantički i višejezični (de/en/grc/sr) --
                              za ozbiljne rezultate

Oba se čuvaju na disk pa se indeks gradi jednom.
"""
from __future__ import annotations

import json
import pickle
import sys
from dataclasses import asdict, dataclass
from pathlib import Path

import numpy as np

from . import config
from .graph import page_iri


@dataclass
class Passage:
    pid: int
    url: str
    iri: str
    title: str
    page_type: str
    pdf_page: int | None
    text: str


# ---------------------------------------------------------------------
#  Segmentacija
# ---------------------------------------------------------------------
def split_text(text: str, size: int, overlap: int) -> list[str]:
    """Deli po pasusima dok može, pa po dužini -- isti pristup kao
    ekg/llm_extract.py, samo manji segmenti."""
    text = text.strip()
    if len(text) <= size:
        return [text] if text else []

    out, buf = [], ""
    for para in text.split("\n\n"):
        if len(buf) + len(para) + 2 <= size:
            buf = f"{buf}\n\n{para}" if buf else para
            continue
        if buf:
            out.append(buf)
        while len(para) > size:
            out.append(para[:size])
            para = para[size - overlap :]
        buf = para
    if buf:
        out.append(buf)
    return [p for p in out if p.strip()]


def iter_passages(path: Path = None, limit: int = None) -> list[Passage]:
    path = path or config.PAGES_JSONL
    if not path.exists():
        raise FileNotFoundError(
            f"Nema korpusa: {path}\n"
            "Uzmi data/all/pages.jsonl od tima ili ga napravi sa parser/parse.py."
        )

    passages: list[Passage] = []
    pid = 0
    with path.open(encoding="utf-8") as fh:
        for n, line in enumerate(fh):
            if limit and n >= limit:
                break
            r = json.loads(line)
            text = r.get("text") or ""
            if not text.strip():
                continue                      # 1.491 zapis bez sadržaja
            url = r["url"]
            iri = page_iri(url)
            title = r.get("title") or ""
            ptype = r.get("page_type") or ""

            # PDF: \f razdvaja stranice, pa se zadržava broj stranice.
            units = (
                [(i + 1, t) for i, t in enumerate(text.split("\f"))]
                if r.get("format") == "pdf"
                else [(None, text)]
            )
            for pdf_page, unit in units:
                for chunk in split_text(unit, config.PASSAGE_CHARS, config.PASSAGE_OVERLAP):
                    passages.append(
                        Passage(pid, url, iri, title, ptype, pdf_page, chunk)
                    )
                    pid += 1
    return passages


# ---------------------------------------------------------------------
#  Embederi
# ---------------------------------------------------------------------
class TfidfEmbedder:
    name = "tfidf"

    def __init__(self):
        from sklearn.feature_extraction.text import TfidfVectorizer

        self.vec = TfidfVectorizer(
            lowercase=True,
            sublinear_tf=True,
            strip_accents=None,          # grčki akcenti i umlauti ostaju
            analyzer="char_wb",          # radi i za nemačke složenice
            ngram_range=(3, 5),
            min_df=2,
            max_features=300_000,
        )

    def fit_transform(self, texts: list[str]):
        return self.vec.fit_transform(texts)

    def transform(self, texts: list[str]):
        return self.vec.transform(texts)


class SentenceTransformerEmbedder:
    name = "sbert"

    # TODO: proveri koji model najbolje pokriva de/grc; ovaj je dobar default
    MODEL = "sentence-transformers/paraphrase-multilingual-MiniLM-L12-v2"

    def __init__(self, model: str = None):
        from sentence_transformers import SentenceTransformer

        self.m = SentenceTransformer(model or self.MODEL)

    def fit_transform(self, texts: list[str]):
        return self.transform(texts)

    def transform(self, texts: list[str]):
        return self.m.encode(
            texts, batch_size=64, convert_to_numpy=True,
            normalize_embeddings=True, show_progress_bar=True,
        ).astype(np.float32)


EMBEDDERS = {"tfidf": TfidfEmbedder, "sbert": SentenceTransformerEmbedder}


# ---------------------------------------------------------------------
#  Indeks
# ---------------------------------------------------------------------
class PassageIndex:
    def __init__(self, passages: list[Passage], matrix, embedder):
        self.passages = passages
        self.matrix = matrix
        self.embedder = embedder

    # -- izgradnja ----------------------------------------------------
    @classmethod
    def build(cls, embedder_name: str = "tfidf", limit: int = None) -> "PassageIndex":
        passages = iter_passages(limit=limit)
        print(f"[indeks] {len(passages):,} pasusa", file=sys.stderr)
        embedder = EMBEDDERS[embedder_name]()
        matrix = embedder.fit_transform([p.text for p in passages])
        return cls(passages, matrix, embedder)

    # -- upit ---------------------------------------------------------
    def search(self, query: str, k: int = None) -> list[tuple[Passage, float]]:
        k = k or config.TOP_K_PASSAGES
        q = self.embedder.transform([query])
        scores = (self.matrix @ q.T)
        scores = np.asarray(scores.todense()).ravel() if hasattr(scores, "todense") else scores.ravel()
        top = np.argpartition(-scores, min(k, len(scores) - 1))[:k]
        top = top[np.argsort(-scores[top])]
        return [(self.passages[i], float(scores[i])) for i in top if scores[i] > 0]

    # -- disk ---------------------------------------------------------
    def save(self, out_dir: Path = None):
        out_dir = out_dir or config.INDEX_DIR
        out_dir.mkdir(parents=True, exist_ok=True)
        with (out_dir / "passages.jsonl").open("w", encoding="utf-8") as fh:
            for p in self.passages:
                fh.write(json.dumps(asdict(p), ensure_ascii=False) + "\n")
        with (out_dir / "embedder.pkl").open("wb") as fh:
            pickle.dump(self.embedder, fh)
        if hasattr(self.matrix, "tocsr"):
            from scipy.sparse import save_npz

            save_npz(out_dir / "matrix.npz", self.matrix.tocsr())
        else:
            np.save(out_dir / "matrix.npy", self.matrix)
        print(f"[indeks] sačuvan u {out_dir}", file=sys.stderr)

    @classmethod
    def load(cls, out_dir: Path = None) -> "PassageIndex":
        out_dir = out_dir or config.INDEX_DIR
        pf = out_dir / "passages.jsonl"
        if not pf.exists():
            raise FileNotFoundError(
                f"Nema indeksa u {out_dir}. Pokreni: python -m graphrag.cli index"
            )
        passages = [Passage(**json.loads(l)) for l in pf.open(encoding="utf-8")]
        with (out_dir / "embedder.pkl").open("rb") as fh:
            embedder = pickle.load(fh)
        if (out_dir / "matrix.npz").exists():
            from scipy.sparse import load_npz

            matrix = load_npz(out_dir / "matrix.npz")
        else:
            matrix = np.load(out_dir / "matrix.npy")
        return cls(passages, matrix, embedder)
