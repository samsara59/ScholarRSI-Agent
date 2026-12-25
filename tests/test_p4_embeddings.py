"""Unit tests for P4 embedding HTTP adapters; all HTTP calls are mocked."""

import json
import sys
import unittest
from io import BytesIO
from pathlib import Path
from unittest.mock import patch
from urllib.error import HTTPError

ROOT = Path(__file__).resolve().parents[1]
SRC = ROOT / "src"
if str(SRC) not in sys.path:
    sys.path.insert(0, str(SRC))

from scholar_rsi.adapters.llm.embedding_clients import (
    EmbeddingRequestError,
    OllamaEmbeddingClient,
    OpenAICompatibleEmbeddingClient,
)


class FakeResponse:
    def __init__(self, payload):
        self.payload = json.dumps(payload).encode("utf-8")

    def __enter__(self):
        return self

    def __exit__(self, *args):
        return False

    def read(self):
        return self.payload


class P4EmbeddingAdapterTests(unittest.TestCase):
    @patch("scholar_rsi.adapters.llm.embedding_clients.request.urlopen")
    def test_ollama_batch_embed_endpoint(self, urlopen):
        urlopen.return_value = FakeResponse({
            "embeddings": [[0.1, 0.2], [0.3, 0.4]]
        })
        client = OllamaEmbeddingClient()
        result = client.embed(["first", "second"], model="nomic-embed-text")
        self.assertEqual(result, [[0.1, 0.2], [0.3, 0.4]])
        request = urlopen.call_args.args[0]
        self.assertTrue(request.full_url.endswith("/api/embed"))
        payload = json.loads(request.data.decode("utf-8"))
        self.assertEqual(payload["input"], ["first", "second"])

    @patch("scholar_rsi.adapters.llm.embedding_clients.request.urlopen")
    def test_ollama_legacy_fallback_handles_multiple_texts(self, urlopen):
        urlopen.side_effect = [
            HTTPError("http://localhost/api/embed", 404, "not found", {}, BytesIO(b"")),
            FakeResponse({"embedding": [1.0, 0.0]}),
            FakeResponse({"embedding": [0.0, 1.0]}),
        ]
        client = OllamaEmbeddingClient()
        result = client.embed(["first", "second"], model="legacy-model")
        self.assertEqual(result, [[1.0, 0.0], [0.0, 1.0]])
        self.assertEqual(urlopen.call_count, 3)
        self.assertTrue(urlopen.call_args_list[1].args[0].full_url.endswith("/api/embeddings"))

    @patch("scholar_rsi.adapters.llm.embedding_clients.request.urlopen")
    def test_openai_compatible_response_is_sorted_by_index(self, urlopen):
        urlopen.return_value = FakeResponse({
            "data": [
                {"index": 1, "embedding": [0.0, 1.0]},
                {"index": 0, "embedding": [1.0, 0.0]},
            ]
        })
        client = OpenAICompatibleEmbeddingClient(
            base_url="https://example.test/v1", api_key="test-key"
        )
        result = client.embed(["first", "second"], model="test-embedding")
        self.assertEqual(result, [[1.0, 0.0], [0.0, 1.0]])
        request = urlopen.call_args.args[0]
        self.assertTrue(request.full_url.endswith("/embeddings"))
        self.assertEqual(request.get_header("Authorization"), "Bearer test-key")

    def test_invalid_vectors_are_rejected(self):
        from scholar_rsi.adapters.llm.embedding_clients import _validate_vectors
        with self.assertRaises(EmbeddingRequestError):
            _validate_vectors([[1.0, float("nan")]], 1)
        with self.assertRaises(EmbeddingRequestError):
            _validate_vectors([[1.0], [1.0, 2.0]], 2)


if __name__ == "__main__":
    unittest.main()
