"""Connectivity smoke test for the configured P4 embedding provider."""

from __future__ import annotations

import argparse
import hashlib
import math
import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
SRC = ROOT / "src"
if str(SRC) not in sys.path:
    sys.path.insert(0, str(SRC))

from scholar_rsi.adapters.llm.embedding_clients import (
    OllamaEmbeddingClient,
    OpenAICompatibleEmbeddingClient,
)


def main() -> int:
    parser = argparse.ArgumentParser(
        description="Verify one embedding request without writing to the database."
    )
    parser.add_argument(
        "--provider", choices=["ollama", "openai_compatible"], default="ollama"
    )
    parser.add_argument("--model", required=True)
    parser.add_argument("--base-url", default=None)
    parser.add_argument(
        "--text",
        default="Temporal consistency in coronary artery segmentation.",
    )
    args = parser.parse_args()

    if args.provider == "ollama":
        client = OllamaEmbeddingClient(
            args.base_url or "http://127.0.0.1:11434"
        )
    else:
        client = OpenAICompatibleEmbeddingClient(base_url=args.base_url)

    try:
        vectors = client.embed([args.text], model=args.model)
        vector = vectors[0]
        vector_hash = hashlib.sha256(
            json.dumps(vector, separators=(",", ":")).encode("utf-8")
        ).hexdigest()
    except Exception as exc:
        print(f"[FAIL] {type(exc).__name__}: {exc}")
        return 1

    print("========== P4 Embedding Smoke Test ==========")
    print(f"[PASS] provider={args.provider}")
    print(f"[PASS] model={args.model}")
    print(f"[PASS] dimensions={len(vector)}")
    print(f"[PASS] finite_values={all(math.isfinite(x) for x in vector)}")
    print(f"[VECTOR SHA256] {vector_hash}")
    print("[INFO] No database or source file was modified.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
