
"""Build a semantic embedding index over community reports."""

from __future__ import annotations

import argparse
import hashlib
import json
import time
from pathlib import Path

import numpy as np
import torch
from sentence_transformers import SentenceTransformer


# Configuration

MODEL_NAME = "BAAI/bge-m3"
DEVICE = "cpu"
BATCH_SIZE = 1
CPU_THREADS = 4

ROOT = Path(__file__).resolve().parent
REPORTS_PATH = ROOT / "outputs" / "reports.json"
INDEX_DIR = ROOT / "outputs" / "community_embeddings"


def load_reports(path: Path = REPORTS_PATH) -> dict:
    """Load previously generated community reports."""

    if not path.exists():
        raise FileNotFoundError(
            f"Community reports not found: {path}"
        )

    reports = json.loads(
        path.read_text(encoding="utf-8")
    )

    if not isinstance(reports, dict) or not reports:
        raise ValueError("Invalid or empty community reports.")

    return reports


def report_to_text(report: dict) -> str:
    """Extract the semantic content of a report."""

    parts = [
        report["title"],
        report["summary"],
    ]

    for finding in report.get("findings", []):
        parts.extend([
            finding["summary"],
            finding["explanation"],
        ])

    return "\n".join(
        part.strip() for part in parts if part.strip()
    )


def load_model(
    model_name: str = MODEL_NAME,
    offline: bool = False,
) -> SentenceTransformer:
    """Load the embedding model."""

    torch.set_num_threads(CPU_THREADS)

    return SentenceTransformer(
        model_name,
        device=DEVICE,
        local_files_only=offline,
    )


def build_index(
    test: bool = False,
    offline: bool = False,
) -> None:
    """Generate and save community report embeddings."""

    start = time.perf_counter()

    reports = load_reports()
    report_ids = sorted(reports)

    # Keep test and production indexes separate.
    output_dir = INDEX_DIR

    if test:
        report_ids = report_ids[:3]
        output_dir = INDEX_DIR.with_name(
            "community_embeddings_test"
        )

    texts = [
        report_to_text(reports[rid])
        for rid in report_ids
    ]

    if any(not text for text in texts):
        raise ValueError("Empty report text detected.")

    print(f"Reports: {len(report_ids)}")
    print(f"Loading model: {MODEL_NAME}")

    model = load_model(offline=offline)

    # Ensure that no report is silently truncated.
    token_lengths = [
        len(model.tokenizer.encode(
            text,
            add_special_tokens=True,
            truncation=False,
        ))
        for text in texts
    ]

    if max(token_lengths) > model.max_seq_length:
        raise ValueError(
            "At least one report exceeds the model token limit."
        )

    print(f"Max tokens: {max(token_lengths)}")
    print("Generating embeddings...")

    embeddings = model.encode(
        texts,
        batch_size=BATCH_SIZE,
        normalize_embeddings=True,
        convert_to_numpy=True,
        show_progress_bar=True,
    ).astype(np.float32)

    # Validate the generated vectors.
    if embeddings.shape != (len(report_ids), 1024):
        raise ValueError("Unexpected embedding dimensions.")

    if not np.isfinite(embeddings).all():
        raise ValueError("Invalid embedding values.")

    norms = np.linalg.norm(embeddings, axis=1)

    if not np.allclose(norms, 1.0, atol=1e-5):
        raise ValueError("Embeddings are not normalized.")

    # Metadata preserves the mapping from vectors to reports.
    metadata = {
        "index_version": 1,
        "model": MODEL_NAME,
        "device": DEVICE,
        "dimensions": int(embeddings.shape[1]),
        "dtype": str(embeddings.dtype),
        "normalized": True,
        "max_seq_length": int(model.max_seq_length),
        "num_reports": len(report_ids),
        "reports_sha256": hashlib.sha256(
            REPORTS_PATH.read_bytes()
        ).hexdigest(),
        "text_fields": [
            "title",
            "summary",
            "findings.summary",
            "findings.explanation",
        ],
        "reports": [
            {
                "id": rid,
                "title": reports[rid]["title"],
                "level": reports[rid]["level"],
                "token_count": token_lengths[i],
            }
            for i, rid in enumerate(report_ids)
        ],
    }

    # Save index to disk.
    output_dir.mkdir(parents=True, exist_ok=True)

    np.save(
        output_dir / "embeddings.npy",
        embeddings,
        allow_pickle=False,
    )

    (output_dir / "metadata.json").write_text(
        json.dumps(
            metadata,
            ensure_ascii=False,
            indent=2,
        ),
        encoding="utf-8",
    )

    elapsed = time.perf_counter() - start

    print("\nIndex successfully built.")
    print("Embedding shape:", embeddings.shape)
    print("Data type:", embeddings.dtype)
    print("Vector size (bytes):", embeddings.nbytes)
    print("Elapsed time:", round(elapsed, 2), "s")
    print("Output directory:", output_dir)


def main() -> None:
    parser = argparse.ArgumentParser(
        description="Build community report embedding index."
    )

    parser.add_argument(
        "--test",
        action="store_true",
        help="Build a separate test index over three reports.",
    )

    parser.add_argument(
        "--offline",
        action="store_true",
        help="Load the model from the local cache only.",
    )

    args = parser.parse_args()

    build_index(
        test=args.test,
        offline=args.offline,
    )


if __name__ == "__main__":
    main()
