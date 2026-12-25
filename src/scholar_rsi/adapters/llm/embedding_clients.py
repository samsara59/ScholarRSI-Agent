"""Embedding adapters for Ollama and OpenAI-compatible APIs.

No third-party HTTP dependency is required. API keys are read from the
environment and are never persisted by this module.
"""

from __future__ import annotations

import json
import math
import os
from urllib import error, request


class EmbeddingRequestError(RuntimeError):
    pass


def _validate_vectors(vectors, expected_count: int) -> list[list[float]]:
    if not isinstance(vectors, list) or len(vectors) != expected_count:
        raise EmbeddingRequestError(
            f"Embedding 数量不匹配：期望 {expected_count}，实际 "
            f"{len(vectors) if isinstance(vectors, list) else 'invalid'}"
        )
    result = []
    dimensions = None
    for index, vector in enumerate(vectors):
        if not isinstance(vector, (list, tuple)) or not vector:
            raise EmbeddingRequestError(f"第 {index + 1} 个向量为空或格式错误")
        try:
            values = [float(value) for value in vector]
        except (TypeError, ValueError) as exc:
            raise EmbeddingRequestError(f"第 {index + 1} 个向量含非数值元素") from exc
        if not all(math.isfinite(value) for value in values):
            raise EmbeddingRequestError(f"第 {index + 1} 个向量含 NaN/Inf")
        if dimensions is None:
            dimensions = len(values)
        elif len(values) != dimensions:
            raise EmbeddingRequestError("同一批 Embedding 的维度不一致")
        result.append(values)
    return result


class OllamaEmbeddingClient:
    def __init__(self, base_url: str = "http://127.0.0.1:11434", timeout: int = 180):
        self.base_url = base_url.rstrip("/")
        self.timeout = int(timeout)

    def embed(self, texts: list[str], *, model: str) -> list[list[float]]:
        if not texts or not model.strip():
            raise ValueError("texts 和 embedding model 不能为空")
        payload = {"model": model, "input": texts}
        req = request.Request(
            self.base_url + "/api/embed",
            data=json.dumps(payload, ensure_ascii=False).encode("utf-8"),
            headers={"Content-Type": "application/json"},
            method="POST",
        )
        try:
            with request.urlopen(req, timeout=self.timeout) as response:
                data = json.loads(response.read().decode("utf-8"))
            vectors = data.get("embeddings")
            if vectors is None and isinstance(data.get("embedding"), list):
                vectors = [data["embedding"]]
            return _validate_vectors(vectors, len(texts))
        except error.HTTPError as exc:
            # Compatibility with older Ollama versions exposing /api/embeddings.
            if exc.code != 404:
                body = exc.read(2000).decode("utf-8", errors="replace")
                raise EmbeddingRequestError(
                    f"Ollama Embedding HTTP {exc.code}: {body}"
                ) from exc
        except error.URLError as exc:
            raise EmbeddingRequestError(f"无法连接 Ollama Embedding 服务：{exc}") from exc
        except (json.JSONDecodeError, UnicodeDecodeError) as exc:
            raise EmbeddingRequestError("Ollama Embedding 返回了无效 JSON") from exc

        # Older single-text endpoint.
        legacy_vectors = []
        try:
            for text in texts:
                legacy = request.Request(
                    self.base_url + "/api/embeddings",
                    data=json.dumps(
                        {"model": model, "prompt": text}, ensure_ascii=False
                    ).encode("utf-8"),
                    headers={"Content-Type": "application/json"},
                    method="POST",
                )
                with request.urlopen(legacy, timeout=self.timeout) as response:
                    data = json.loads(response.read().decode("utf-8"))
                legacy_vectors.append(data.get("embedding"))
            return _validate_vectors(legacy_vectors, len(texts))
        except (
            error.URLError, error.HTTPError, json.JSONDecodeError, UnicodeDecodeError
        ) as exc:
            raise EmbeddingRequestError(
                f"Ollama 旧版 Embedding 接口调用失败：{exc}"
            ) from exc


class OpenAICompatibleEmbeddingClient:
    def __init__(
        self,
        base_url: str | None = None,
        api_key: str | None = None,
        timeout: int = 180,
    ):
        self.base_url = (
            base_url or os.getenv(
                "SCHOLAR_RSI_OPENAI_BASE_URL", "https://api.openai.com/v1"
            )
        ).rstrip("/")
        self.api_key = api_key or os.getenv("SCHOLAR_RSI_OPENAI_API_KEY", "")
        self.timeout = int(timeout)

    def embed(self, texts: list[str], *, model: str) -> list[list[float]]:
        if not texts or not model.strip():
            raise ValueError("texts 和 embedding model 不能为空")
        if not self.api_key:
            raise EmbeddingRequestError(
                "未设置 SCHOLAR_RSI_OPENAI_API_KEY；API Key 不会写入数据库"
            )
        payload = {"model": model, "input": texts}
        req = request.Request(
            self.base_url + "/embeddings",
            data=json.dumps(payload, ensure_ascii=False).encode("utf-8"),
            headers={
                "Content-Type": "application/json",
                "Authorization": "Bearer " + self.api_key,
            },
            method="POST",
        )
        try:
            with request.urlopen(req, timeout=self.timeout) as response:
                data = json.loads(response.read().decode("utf-8"))
        except error.HTTPError as exc:
            body = exc.read(2000).decode("utf-8", errors="replace")
            raise EmbeddingRequestError(
                f"兼容 Embedding API HTTP {exc.code}: {body}"
            ) from exc
        except error.URLError as exc:
            raise EmbeddingRequestError(f"无法连接兼容 Embedding API：{exc}") from exc
        except (json.JSONDecodeError, UnicodeDecodeError) as exc:
            raise EmbeddingRequestError("兼容 Embedding API 返回了无效 JSON") from exc

        items = data.get("data")
        if not isinstance(items, list):
            raise EmbeddingRequestError("兼容 Embedding API 缺少 data 数组")
        try:
            items = sorted(items, key=lambda item: int(item.get("index", 0)))
            vectors = [item["embedding"] for item in items]
        except (KeyError, TypeError, ValueError) as exc:
            raise EmbeddingRequestError("兼容 Embedding API 的 data 结构无效") from exc
        return _validate_vectors(vectors, len(texts))
