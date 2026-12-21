
"""Semantic retrieval over community reports using cosine similarity."""

from __future__ import annotations

import argparse
import hashlib
import json
import time
from pathlib import Path

import numpy as np

from .community_index import (
    INDEX_DIR,
    REPORTS_PATH,
    load_reports,
    load_model,
)


class GlobalSearch:
    """Search community reports using normalized dense embeddings."""

    def __init__(
        self,
        index_dir: Path = INDEX_DIR,
        offline: bool = False,
    ):
        start = time.perf_counter()

        # Load previously generated embeddings.
        self.embeddings = np.load(
            index_dir / "embeddings.npy",
            allow_pickle=False,
        )

        # Load embedding metadata.
        self.metadata = json.loads(
            (index_dir / "metadata.json")
            .read_text(encoding="utf-8")
        )

        # Load original community reports.
        self.reports = load_reports()

        self.report_ids = [
            report["id"]
            for report in self.metadata["reports"]
        ]

        self._validate_index()

        # Use the same model that generated report embeddings.
        self.model = load_model(
            model_name=self.metadata["model"],
            offline=offline,
        )

        if (
            self.model.get_embedding_dimension()
            != self.embeddings.shape[1]
        ):
            raise ValueError("Model and index dimensions differ.")

        if self.model.max_seq_length != self.metadata["max_seq_length"]:
            raise ValueError("Model token limit differs from index.")

        self.loading_time = time.perf_counter() - start

    def _validate_index(self) -> None:
        """Validate embedding index consistency."""

        current_hash = hashlib.sha256(
            REPORTS_PATH.read_bytes()
        ).hexdigest()

        if current_hash != self.metadata["reports_sha256"]:
            raise ValueError(
                "Community reports have changed. Rebuild the index."
            )

        expected_shape = (
            len(self.report_ids),
            self.metadata["dimensions"],
        )

        if self.embeddings.shape != expected_shape:
            raise ValueError("Invalid embedding matrix shape.")

        if len(set(self.report_ids)) != len(self.report_ids):
            raise ValueError("Duplicate report IDs in metadata.")

        if set(self.report_ids) != set(self.reports):
            raise ValueError("Index and report IDs do not match.")

        if not np.isfinite(self.embeddings).all():
            raise ValueError("Invalid embedding values.")

        norms = np.linalg.norm(
            self.embeddings,
            axis=1,
        )

        if not np.allclose(norms, 1.0, atol=1e-5):
            raise ValueError("Index embeddings are not normalized.")

    def search(
        self,
        query: str,
        k: int = 5,
        level: str = "all",
    ) -> list[dict]:
        """Return the top-k most relevant community reports."""

        query = query.strip()

        if not query:
            raise ValueError("Query cannot be empty.")

        if k < 1:
            raise ValueError("k must be positive.")

        if level not in {"all", "coarse", "fine"}:
            raise ValueError("Invalid community level.")

        # 1. Validate query length.
        query_tokens = self.model.tokenizer.encode(
            query,
            add_special_tokens=True,
            truncation=False,
        )

        if len(query_tokens) > self.model.max_seq_length:
            raise ValueError("Query exceeds model token limit.")

        # 2. Generate the query embedding.
        query_embedding = self.model.encode(
            [query],
            batch_size=1,
            normalize_embeddings=True,
            convert_to_numpy=True,
            show_progress_bar=False,
        ).astype(np.float32)

        # 3. Compute cosine similarity.
        # Both query and report vectors are normalized.
        scores = (
            self.embeddings @ query_embedding.T
        ).ravel()

        # 4. Filter communities by level.
        candidate_indices = np.array(
            [
                i
                for i, rid in enumerate(self.report_ids)
                if level == "all"
                or self.reports[rid]["level"] == level
            ],
            dtype=np.int64,
        )

        if candidate_indices.size == 0:
            return []

        # 5. Sort candidates by decreasing similarity.
        ranked_indices = candidate_indices[
            np.argsort(
                -scores[candidate_indices],
                kind="stable",
            )
        ]

        # 6. Select the top-k communities.
        top_indices = ranked_indices[:k]

        results = []

        for rank, i in enumerate(top_indices, start=1):
            rid = self.report_ids[i]
            report = self.reports[rid]

            results.append({
                "rank": rank,
                "community_id": rid,
                "title": report["title"],
                "level": report["level"],
                "score": float(scores[i]),
                "report": report,
            })

        return results


def main() -> None:
    parser = argparse.ArgumentParser(
        description="Semantic search over community reports."
    )

    parser.add_argument(
        "query",
        type=str,
        help="User question.",
    )

    parser.add_argument(
        "--top-k",
        type=int,
        default=5,
        help="Number of relevant communities.",
    )

    parser.add_argument(
        "--level",
        choices=["all", "coarse", "fine"],
        default="all",
        help="Community level.",
    )

    parser.add_argument(
        "--offline",
        action="store_true",
        help="Use the locally cached embedding model.",
    )

    args = parser.parse_args()

    searcher = GlobalSearch(offline=args.offline)

    start = time.perf_counter()

    results = searcher.search(
        query=args.query,
        k=args.top_k,
        level=args.level,
    )

    elapsed = time.perf_counter() - start

    print("\nGLOBAL SEARCH")
    print("=" * 70)
    print("Query:", args.query)
    print("Model:", searcher.metadata["model"])
    print("Level:", args.level)
    print("Indexed reports:", len(searcher.report_ids))
    print("Model and index loading time:",
          round(searcher.loading_time, 3), "s")
    print("Search time:", round(elapsed, 3), "s")
    print("=" * 70)

    for result in results:
        print(
            f"\n{result['rank']}. "
            f"[{result['community_id']}] "
            f"{result['title']}"
        )

        print("Level:", result["level"])
        print(f"Cosine similarity: {result['score']:.4f}")
        print("Summary:", result["report"]["summary"])
        print("-" * 70)


if __name__ == "__main__":
    main()
