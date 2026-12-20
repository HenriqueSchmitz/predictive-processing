"""Anthropic Messages API Model implementation."""

from __future__ import annotations

import json
from typing import Any, Optional

from aeb.models.base import Model, ModelSession, ToolCall, ToolOutput
from aeb.models.config import DecodingConfig
from aeb.models.factory import ModelFactory
from aeb.models.http import RateLimiter, post_with_retry, require_api_key
from aeb.schema import ToolSchema


class _AnthropicSession(ModelSession):
    def __init__(
        self,
        model: AnthropicModel,
        system_prompt: str,
        user_prompt: str,
        tools: list[ToolSchema],
    ) -> None:
        self._model = model
        self._system_prompt = system_prompt
        self._tools = [
            {
                "name": t.name,
                "description": t.description,
                "input_schema": t.parameters,
            }
            for t in tools
        ]
        self._messages: list[dict[str, Any]] = [{"role": "user", "content": user_prompt}]
        self._last_generation: Optional[dict[str, Any]] = None

    def step(self, tool_outputs: list[ToolOutput]) -> list[ToolCall]:
        if tool_outputs:
            self._messages.append(
                {
                    "role": "user",
                    "content": [
                        {
                            "type": "tool_result",
                            "tool_use_id": out.call_id,
                            "content": json.dumps(out.output, sort_keys=True),
                        }
                        for out in tool_outputs
                    ],
                }
            )

        dec = self._model.decoding
        payload: dict[str, Any] = {
            "model": self._model.model_name,
            "system": self._system_prompt,
            "temperature": dec.temperature,
            "max_tokens": dec.max_output_tokens,
            "tools": self._tools,
            "messages": self._messages,
        }
        data = post_with_retry(
            self._model.endpoint,
            self._model.headers(),
            payload,
            rate_limiter=self._model.rate_limiter,
        )
        blocks: list[dict[str, Any]] = data.get("content", [])
        self._messages.append({"role": "assistant", "content": blocks})

        text_blocks = [str(b.get("text", "")) for b in blocks if b.get("type") == "text"]
        thinking_blocks = [str(b.get("thinking", "")) for b in blocks if b.get("type") == "thinking"]
        calls = [
            ToolCall(
                name=str(b.get("name", "")),
                args=dict(b.get("input", {})),
                call_id=str(b.get("id", "")),
            )
            for b in blocks
            if b.get("type") == "tool_use"
        ]
        self._last_generation = {
            "text": "\n".join(text_blocks) if text_blocks else None,
            "thinking": "\n".join(thinking_blocks) if thinking_blocks else None,
            "finish_reason": data.get("stop_reason"),
            "usage": data.get("usage"),
            "raw_content": blocks,
        }
        return calls

    def last_generation(self) -> Optional[dict[str, Any]]:
        return self._last_generation

    def get_conversation(self) -> Optional[list[dict[str, Any]]]:
        return list(self._messages)


@ModelFactory.register("anthropic")
class AnthropicModel(Model):
    """Anthropic Messages model using native tool_use/tool_result sessions."""

    def __init__(
        self,
        name: str,
        model_name: str,
        *,
        decoding: Optional[DecodingConfig] = None,
        api_key_env: Optional[str] = None,
        base_url: Optional[str] = None,
        supports_seed: bool = False,
        rpm_limit: Optional[int] = 60,
    ) -> None:
        self.name = name
        self.model_name = model_name
        self.decoding = decoding or DecodingConfig()
        self.api_key_env = api_key_env or "ANTHROPIC_API_KEY"
        self.supports_seed = supports_seed
        self.rate_limiter = RateLimiter(rpm_limit)
        base = (base_url or "https://api.anthropic.com/v1").rstrip("/")
        self.endpoint = f"{base}/messages"

    def headers(self) -> dict[str, str]:
        api_key = require_api_key(self.api_key_env)
        return {
            "x-api-key": api_key,
            "anthropic-version": "2023-06-01",
            "content-type": "application/json",
        }

    def start_session(
        self,
        system_prompt: str,
        user_prompt: str,
        tools: list[ToolSchema],
    ) -> ModelSession:
        return _AnthropicSession(self, system_prompt, user_prompt, tools)
