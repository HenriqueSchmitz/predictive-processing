"""OpenAI / OpenAI-compatible Chat Completions Model implementation."""

from __future__ import annotations

import json
from typing import Any, Optional

from aeb.models.base import Model, ModelSession, ToolCall, ToolOutput
from aeb.models.config import DecodingConfig, ModelEntry
from aeb.models.http import RateLimiter, post_with_retry, require_api_key
from aeb.schema import ToolSchema


class _OpenAISession(ModelSession):
    def __init__(
        self,
        model: OpenAIModel,
        system_prompt: str,
        user_prompt: str,
        tools: list[ToolSchema],
    ) -> None:
        self._model = model
        self._tools = [{"type": "function", "function": t.model_dump()} for t in tools]
        self._messages: list[dict[str, Any]] = [
            {"role": "system", "content": system_prompt},
            {"role": "user", "content": user_prompt},
        ]

    def step(self, tool_outputs: list[ToolOutput]) -> list[ToolCall]:
        for out in tool_outputs:
            self._messages.append(
                {
                    "role": "tool",
                    "tool_call_id": out.call_id,
                    "name": out.name,
                    "content": json.dumps(out.output, sort_keys=True),
                }
            )

        entry = self._model.entry
        dec = self._model.decoding
        payload: dict[str, Any] = {
            "model": entry.model_name,
            "temperature": dec.temperature,
            "max_tokens": dec.max_output_tokens,
            "messages": self._messages,
            "tools": self._tools,
            "tool_choice": "auto",
        }
        if dec.seed is not None and entry.supports_seed:
            payload["seed"] = dec.seed

        data = post_with_retry(
            self._model.endpoint,
            self._model.headers(),
            payload,
            rate_limiter=self._model.rate_limiter,
        )
        msg: dict[str, Any] = data["choices"][0]["message"]
        self._messages.append(msg)

        calls: list[ToolCall] = []
        for tc in msg.get("tool_calls") or []:
            fn = tc.get("function", {})
            raw_args = fn.get("arguments", "{}")
            try:
                parsed_args = json.loads(raw_args) if isinstance(raw_args, str) else dict(raw_args)
            except json.JSONDecodeError:
                parsed_args = {}
            calls.append(
                ToolCall(
                    name=str(fn.get("name", "")),
                    args=parsed_args,
                    call_id=str(tc.get("id", "")),
                )
            )
        return calls


class OpenAIModel(Model):
    """OpenAI Chat Completions model using native OpenAI message sessions."""

    def __init__(
        self,
        name: str,
        entry: ModelEntry,
        decoding: Optional[DecodingConfig] = None,
        rate_limiter: Optional[RateLimiter] = None,
    ) -> None:
        self.name = name
        self.entry = entry
        self.decoding = decoding or DecodingConfig()
        self.rate_limiter = rate_limiter
        base = (entry.base_url or "https://api.openai.com/v1").rstrip("/")
        self.endpoint = f"{base}/chat/completions"

    def headers(self) -> dict[str, str]:
        api_key = require_api_key(self.entry.api_key_env or "OPENAI_API_KEY")
        return {"Authorization": f"Bearer {api_key}", "Content-Type": "application/json"}

    def start_session(
        self,
        system_prompt: str,
        user_prompt: str,
        tools: list[ToolSchema],
    ) -> ModelSession:
        return _OpenAISession(self, system_prompt, user_prompt, tools)
