from __future__ import annotations

import json
import unittest
from unittest.mock import Mock, patch

from scholar_rsi.adapters.llm.literature_clients import (
    LLMRequestError,
    OllamaChatClient,
)


def response(payload):
    item = Mock()
    item.__enter__ = Mock(return_value=item)
    item.__exit__ = Mock(return_value=False)
    item.read.return_value = json.dumps(payload).encode("utf-8")
    return item


class OllamaAdaptiveOutputTests(unittest.TestCase):
    def test_length_truncation_retries_512_1024_2048(self):
        replies = [
            response({
                "done_reason": "length",
                "eval_count": 512,
                "message": {"content": '{"partial":'},
            }),
            response({
                "done_reason": "length",
                "eval_count": 1024,
                "message": {"content": '{"partial": true'},
            }),
            response({
                "done_reason": "stop",
                "eval_count": 80,
                "message": {"content": '{"ok": true}'},
            }),
        ]

        with patch(
            "scholar_rsi.adapters.llm.literature_clients.request.urlopen",
            side_effect=replies,
        ) as open_url:
            result = OllamaChatClient().complete(
                system="system",
                prompt="prompt",
                model="test-chat",
                temperature=0.0,
                num_predict=512,
            )

        budgets = [
            json.loads(call.args[0].data.decode("utf-8"))["options"]["num_predict"]
            for call in open_url.call_args_list
        ]
        self.assertEqual(budgets, [512, 1024, 2048])
        self.assertEqual(result, '{"ok": true}')

    def test_truncated_output_is_never_returned_as_success(self):
        replies = [
            response({
                "done_reason": "length",
                "eval_count": 512,
                "message": {"content": '{"partial":'},
            }),
            response({
                "done_reason": "length",
                "eval_count": 1024,
                "message": {"content": '{"partial": true'},
            }),
            response({
                "done_reason": "length",
                "eval_count": 2048,
                "message": {"content": '{"partial": true'},
            }),
        ]

        with patch(
            "scholar_rsi.adapters.llm.literature_clients.request.urlopen",
            side_effect=replies,
        ):
            with self.assertRaisesRegex(LLMRequestError, "仍被截断"):
                OllamaChatClient().complete(
                    system="system",
                    prompt="prompt",
                    model="test-chat",
                    temperature=0.0,
                    num_predict=512,
                )


if __name__ == "__main__":
    unittest.main(verbosity=2)
