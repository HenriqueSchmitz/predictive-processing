"""OpenAI / OpenAI-compatible Chat Completions Model implementation."""

from __future__ import annotations

import json
from typing import Any, Optional

from aeb.models.base import Model, ModelSession, ToolCall, ToolOutput
from aeb.models.config import DecodingConfig
from aeb.models.factory import ModelFactory
from aeb.models.http import RateLimiter, post_with_retry, require_api_key, resolve_vertex_token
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
        self._last_generation: Optional[dict[str, Any]] = None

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

        dec = self._model.decoding
        payload: dict[str, Any] = {
            "model": self._model.model_name,
            "temperature": dec.temperature,
            "max_tokens": dec.max_output_tokens,
            "messages": self._messages,
            "tools": self._tools,
            "tool_choice": "auto",
        }
        if dec.seed is not None and self._model.supports_seed:
            payload["seed"] = dec.seed

        data = post_with_retry(
            self._model.endpoint,
            self._model.headers(),
            payload,
            rate_limiter=self._model.rate_limiter,
        )
        choice: dict[str, Any] = (data.get("choices") or [{}])[0]
        msg: dict[str, Any] = choice["message"]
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
        self._last_generation = {
            "text": msg.get("content"),
            "finish_reason": choice.get("finish_reason"),
            "usage": data.get("usage"),
            "raw_message": msg,
        }
        return calls

    def last_generation(self) -> Optional[dict[str, Any]]:
        return self._last_generation

    def get_conversation(self) -> Optional[list[dict[str, Any]]]:
        return list(self._messages)


@ModelFactory.register("openai")
class OpenAIModel(Model):
    """OpenAI / Vertex AI OpenAI-compatible Chat Completions model."""

    def __init__(
        self,
        name: str,
        model_name: str,
        *,
        decoding: Optional[DecodingConfig] = None,
        api_key_env: Optional[str] = None,
        base_url: Optional[str] = None,
        project_id: Optional[str] = None,
        location: str = "global",
        token_file: Optional[str] = None,
        supports_seed: bool = True,
        rpm_limit: Optional[int] = 60,
    ) -> None:
        self.name = name
        self.model_name = model_name
        self.decoding = decoding or DecodingConfig()
        self.api_key_env = api_key_env or "OPENAI_API_KEY"
        self.project_id = project_id
        self.location = location
        self.token_file = token_file
        self.supports_seed = supports_seed
        self.rate_limiter = RateLimiter(rpm_limit)
        if project_id:
            host = (
                "aiplatform.googleapis.com"
                if location == "global"
                else f"{location}-aiplatform.googleapis.com"
            )
            base = (
                base_url
                or f"https://{host}/v1/projects/{project_id}/locations/{location}/endpoints/openapi"
            ).rstrip("/")
        else:
            base = (base_url or "https://api.openai.com/v1").rstrip("/")
        self.endpoint = f"{base}/chat/completions"

    def headers(self) -> dict[str, str]:
        if self.project_id:
            token = resolve_vertex_token(self.token_file)
            return {
                "Authorization": f"Bearer {token}",
                "Content-Type": "application/json",
                "X-Goog-User-Project": self.project_id,
            }
        api_key = require_api_key(self.api_key_env)
        return {"Authorization": f"Bearer {api_key}", "Content-Type": "application/json"}

    def start_session(
        self,
        system_prompt: str,
        user_prompt: str,
        tools: list[ToolSchema],
    ) -> ModelSession:
        return _OpenAISession(self, system_prompt, user_prompt, tools)
