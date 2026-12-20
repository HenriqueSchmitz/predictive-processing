"""Google Gemini REST API Model implementation with native contents & thoughtSignature preservation."""

from __future__ import annotations

import os
from pathlib import Path
from typing import Any, Optional

from aeb.models.base import Model, ModelSession, ToolCall, ToolOutput
from aeb.models.config import DecodingConfig
from aeb.models.factory import ModelFactory
from aeb.models.http import RateLimiter, post_with_retry, require_api_key
from aeb.schema import ToolSchema


def _resolve_vertex_token(token_file: Optional[str] = None) -> str:
    """Resolve an OAuth bearer token for Vertex AI from env or token file."""
    direct = os.environ.get("CLOUDSDK_AUTH_ACCESS_TOKEN") or os.environ.get("VERTEX_ACCESS_TOKEN")
    if direct:
        return direct.strip()
    candidate = (
        token_file
        or os.environ.get("CLOUDSDK_AUTH_ACCESS_TOKEN_FILE")
        or "/opt/antigravity/tokens/google-cloud-agy-remote-beta/access_token"
    )
    p = Path(candidate)
    if p.is_file():
        tok = p.read_text(encoding="utf-8").strip()
        if tok:
            return tok
    raise RuntimeError(
        "Missing Vertex AI OAuth access token (set CLOUDSDK_AUTH_ACCESS_TOKEN, "
        "CLOUDSDK_AUTH_ACCESS_TOKEN_FILE, or token_file)."
    )


def _sanitize_gemini_schema(schema: dict[str, Any]) -> dict[str, Any]:
    """Convert JSON Schema Draft 2020-12 to Gemini REST API Schema subset."""
    allowed = {"type", "description", "enum", "properties", "required", "items"}
    out: dict[str, Any] = {}
    for k, v in schema.items():
        if k not in allowed:
            continue
        if k == "properties" and isinstance(v, dict):
            out[k] = {pk: _sanitize_gemini_schema(pv) for pk, pv in v.items() if isinstance(pv, dict)}
        elif k == "items" and isinstance(v, dict):
            out[k] = _sanitize_gemini_schema(v)
        else:
            out[k] = v
    return out


class _GeminiSession(ModelSession):
    def __init__(
        self,
        model: GeminiModel,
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
                "parameters": _sanitize_gemini_schema(t.parameters),
            }
            for t in tools
        ]
        self._contents: list[dict[str, Any]] = [{"role": "user", "parts": [{"text": user_prompt}]}]
        self._turn = 0
        self._last_generation: Optional[dict[str, Any]] = None

    def step(self, tool_outputs: list[ToolOutput]) -> list[ToolCall]:
        if tool_outputs:
            fn_parts = [
                {
                    "functionResponse": {
                        "name": out.name,
                        "response": out.output
                        if isinstance(out.output, dict)
                        else {"result": out.output},
                    }
                }
                for out in tool_outputs
            ]
            self._contents.append({"role": "user", "parts": fn_parts})

        dec = self._model.decoding
        gen_cfg: dict[str, Any] = {
            "temperature": dec.temperature,
            "maxOutputTokens": dec.max_output_tokens,
        }
        if dec.seed is not None and self._model.supports_seed:
            gen_cfg["seed"] = dec.seed

        payload: dict[str, Any] = {
            "systemInstruction": {"parts": [{"text": self._system_prompt}]},
            "contents": self._contents,
            "tools": [{"functionDeclarations": self._tools}],
            "generationConfig": gen_cfg,
        }
        data = post_with_retry(
            self._model.endpoint,
            self._model.headers(),
            payload,
            rate_limiter=self._model.rate_limiter,
        )
        candidate: dict[str, Any] = (data.get("candidates") or [{}])[0]
        content: dict[str, Any] = candidate.get("content", {})
        parts: list[dict[str, Any]] = content.get("parts", [])
        if parts:
            self._contents.append({"role": content.get("role", "model"), "parts": parts})

        text_parts = [str(p["text"]) for p in parts if "text" in p and not p.get("thought")]
        thought_parts = [str(p["text"]) for p in parts if "text" in p and p.get("thought")]
        turn = self._turn
        self._turn += 1
        calls = [
            ToolCall(
                name=str(p["functionCall"]["name"]),
                args=dict(p["functionCall"].get("args", {})),
                call_id=f"g_{turn}_{idx}",
            )
            for idx, p in enumerate(parts)
            if "functionCall" in p
        ]
        self._last_generation = {
            "text": "\n".join(text_parts) if text_parts else None,
            "thinking": "\n".join(thought_parts) if thought_parts else None,
            "finish_reason": candidate.get("finishReason"),
            "usage": data.get("usageMetadata"),
            "raw_parts": parts,
        }
        return calls

    def last_generation(self) -> Optional[dict[str, Any]]:
        return self._last_generation

    def get_conversation(self) -> Optional[list[dict[str, Any]]]:
        return list(self._contents)


@ModelFactory.register("gemini")
class GeminiModel(Model):
    """Google Gemini / Vertex AI model preserving raw parts (including thoughtSignature)."""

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
        self.api_key_env = api_key_env or "GEMINI_API_KEY"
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
            base = (base_url or f"https://{host}/v1beta1").rstrip("/")
            self.endpoint = (
                f"{base}/projects/{project_id}/locations/{location}"
                f"/publishers/google/models/{model_name}:generateContent"
            )
        else:
            base = (base_url or "https://generativelanguage.googleapis.com/v1beta").rstrip("/")
            self.endpoint = f"{base}/models/{model_name}:generateContent"

    def headers(self) -> dict[str, str]:
        if self.project_id:
            token = _resolve_vertex_token(self.token_file)
            return {
                "Authorization": f"Bearer {token}",
                "Content-Type": "application/json",
                "X-Goog-User-Project": self.project_id,
            }
        api_key = require_api_key(self.api_key_env)
        return {"Content-Type": "application/json", "x-goog-api-key": api_key}

    def start_session(
        self,
        system_prompt: str,
        user_prompt: str,
        tools: list[ToolSchema],
    ) -> ModelSession:
        return _GeminiSession(self, system_prompt, user_prompt, tools)
