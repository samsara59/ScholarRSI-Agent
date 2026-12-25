"""Minimal local Ollama and OpenAI-compatible clients for P3 extraction."""

from __future__ import annotations

import json
import os
import time
from urllib import request, error


class LLMRequestError(RuntimeError):
    pass


class OllamaChatClient:
    def __init__(
        self,
        base_url: str = "http://127.0.0.1:11434",
        timeout: int = 120,
    ):
        self.base_url = base_url.rstrip("/")
        self.timeout = int(timeout)

    def complete(
        self,
        *,
        system: str,
        prompt: str,
        model: str,
        temperature: float = 0.1,
        num_predict: int | None = None,
    ) -> str:
        """Retry length-truncated JSON generation with a bounded larger budget."""
        temperature = float(temperature)
        if not 0.0 <= temperature <= 2.0:
            raise ValueError("temperature 必须在 0.0 到 2.0 之间")

        initial_budget = 512 if num_predict is None else max(128, min(int(num_predict), 2048))
        budgets = []
        budget = initial_budget
        while budget not in budgets:
            budgets.append(budget)
            if budget >= 2048:
                break
            budget = min(2048, budget * 2)

        last_eval_count = None
        for attempt, output_budget in enumerate(budgets, 1):
            payload = {
                "model": model,
                "messages": [
                    {"role": "system", "content": system},
                    {"role": "user", "content": prompt},
                ],
                "stream": False,
                "think": False,
                "format": "json",
                "options": {"temperature": temperature, "num_predict": output_budget},
            }
            req = request.Request(
                self.base_url + "/api/chat",
                data=json.dumps(payload).encode("utf-8"),
                headers={"Content-Type": "application/json"},
                method="POST",
            )
            # A stalled Ollama inference can time out during cold model load.
            # Retry at most once for a transient socket timeout. Do NOT retry
            # HTTP errors, model schema failures or invalid JSON here.
            try:
                max_retries = max(0, min(2, int(os.environ.get(
                    "SCHOLAR_RSI_OLLAMA_TIMEOUT_RETRIES", "1"
                ))))
            except (TypeError, ValueError):
                max_retries = 1
            for timeout_attempt in range(max_retries + 1):
                try:
                    with request.urlopen(req, timeout=self.timeout) as response:
                        raw = response.read()
                    break
                except error.HTTPError as exc:
                    body = exc.read().decode("utf-8", errors="replace")
                    raise LLMRequestError(f"Ollama HTTP {exc.code}: {body[:1000]}") from exc
                except (TimeoutError, error.URLError) as exc:
                    is_timeout = isinstance(exc, TimeoutError) or isinstance(
                        getattr(exc, "reason", None), TimeoutError
                    )
                    if not is_timeout:
                        raise LLMRequestError(f"无法连接 Ollama：{exc}") from exc
                    if timeout_attempt == max_retries:
                        raise TimeoutError(
                            "Ollama 单次请求超过 " + str(self.timeout) +
                            " 秒且超时重试耗尽；请检查 ollama ps / 显存 / 模型负载。"
                        ) from exc
                    time.sleep(1)

            try:
                data = json.loads(raw.decode("utf-8"))
            except (json.JSONDecodeError, UnicodeDecodeError) as exc:
                raise LLMRequestError("Ollama 返回了无效 JSON") from exc
            if not isinstance(data, dict):
                raise LLMRequestError("Ollama 响应不是 JSON 对象")

            if data.get("done_reason") == "length":
                last_eval_count = data.get("eval_count")
                if attempt < len(budgets):
                    continue
                raise LLMRequestError(
                    "Ollama 输出在自适应扩容后仍被截断："
                    f"num_predict={output_budget}, eval_count={last_eval_count}。"
                    "请缩短 Critic 输出要求或使用更大上下文模型。"
                )

            message = data.get("message")
            if not isinstance(message, dict):
                raise LLMRequestError("Ollama 响应缺少 message 对象")
            content = message.get("content")
            if not isinstance(content, str) or not content.strip():
                if message.get("thinking"):
                    raise LLMRequestError("Ollama 只返回了 thinking，没有最终回答。")
                raise LLMRequestError("Ollama 未返回有效 message.content")
            return content.strip()

        raise LLMRequestError(f"Ollama 输出被截断：eval_count={last_eval_count}")


class OpenAICompatibleChatClient:
    def __init__(
        self, base_url: str | None = None, api_key: str | None = None,
        timeout: int = 180,
    ):
        self.base_url = (
            base_url or os.getenv("SCHOLAR_RSI_OPENAI_BASE_URL", "https://api.openai.com/v1")
        ).rstrip("/")
        self.api_key = api_key or os.getenv("SCHOLAR_RSI_OPENAI_API_KEY", "")
        self.timeout = int(timeout)

    def complete(self, *, system: str, prompt: str, model: str, temperature: float = 0.1, num_predict: int | None = None) -> str:
        temperature = float(temperature)
        if not 0.0 <= temperature <= 2.0:
            raise ValueError("temperature 必须在 0.0 到 2.0 之间")
        if not self.api_key:
            raise LLMRequestError(
                "未设置 API Key。请设置 SCHOLAR_RSI_OPENAI_API_KEY，或在界面提供密钥。"
            )
        payload = {
            "model": model,
            "temperature": temperature,
            "response_format": {"type": "json_object"},
            **({"max_tokens": max(64, min(int(num_predict), 2048))} if num_predict is not None else {}),
            "messages": [
                {"role": "system", "content": system},
                {"role": "user", "content": prompt},
            ],
        }
        req = request.Request(
            self.base_url + "/chat/completions",
            data=json.dumps(payload).encode("utf-8"),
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
            raise LLMRequestError(f"兼容 API 返回 HTTP {exc.code}：{body}") from exc
        except error.URLError as exc:
            raise LLMRequestError(f"无法连接兼容 API：{exc}") from exc
        except (json.JSONDecodeError, UnicodeDecodeError) as exc:
            raise LLMRequestError("兼容 API 返回了无效 JSON") from exc
        try:
            content = data["choices"][0]["message"]["content"]
        except (KeyError, IndexError, TypeError) as exc:
            raise LLMRequestError("兼容 API 返回结构缺少 choices[0].message.content") from exc
        if not isinstance(content, str) or not content.strip():
            raise LLMRequestError("兼容 API 返回内容为空")
        return content
