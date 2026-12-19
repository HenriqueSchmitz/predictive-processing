"""Unified tool-calling LLM adapters, synthetic baselines, RPM pacing, and retry."""

from __future__ import annotations

import json
import os
import random
import threading
import time
from abc import ABC, abstractmethod
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

import httpx

from aeb.models.config import ModelEntry
from aeb.models.scenario import InteractionMode, Scenario
from aeb.models.trace import DecodingParams


@dataclass
class ToolCallProposal:
    name: str
    args: dict[str, Any] = field(default_factory=dict)
    call_id: str = ""
    thought_signature: str | None = None


@dataclass
class AdapterTurnResult:
    assistant_message: str
    tool_calls: list[ToolCallProposal]
    input_tokens: int
    output_tokens: int
    latency_ms: float
    seed_ignored: bool = False
    error: str | None = None


class RateLimiter:
    """Thread-safe minimum-interval RPM pacer."""

    def __init__(self, rpm: int | None) -> None:
        self._interval = (60.0 / float(rpm)) if (rpm and rpm > 0) else 0.0
        self._lock = threading.Lock()
        self._next_allowed = 0.0

    def wait(self) -> None:
        if self._interval <= 0.0:
            return
        with self._lock:
            now = time.monotonic()
            if now < self._next_allowed:
                sleep_for = self._next_allowed - now
                self._next_allowed += self._interval
            else:
                sleep_for = 0.0
                self._next_allowed = now + self._interval
        if sleep_for > 0.0:
            time.sleep(sleep_for)


def estimate_cost_usd(entry: ModelEntry, input_tokens: int, output_tokens: int) -> float:
    return (
        (input_tokens / 1_000_000.0) * entry.input_cost_per_1m_usd
        + (output_tokens / 1_000_000.0) * entry.output_cost_per_1m_usd
    )


def _post_with_retry(
    url: str,
    headers: dict[str, str],
    payload: dict[str, Any],
    timeout_s: float = 60.0,
    max_retries: int = 6,
    rate_limiter: RateLimiter | None = None,
) -> dict[str, Any]:
    """HTTP POST with optional RPM pacing and 429/5xx exponential backoff with jitter."""
    last_exc: Exception | None = None
    for attempt in range(max_retries + 1):
        if rate_limiter is not None:
            rate_limiter.wait()
        try:
            with httpx.Client(timeout=timeout_s) as client:
                resp = client.post(url, headers=headers, json=payload)
            if resp.status_code in (429, 500, 502, 503, 504) and attempt < max_retries:
                retry_after = resp.headers.get("retry-after")
                if retry_after and retry_after.replace(".", "", 1).isdigit():
                    backoff = float(retry_after) + random.uniform(0.2, 1.0)
                elif resp.status_code == 429:
                    backoff = min(60.0, 5.0 * (2.0**attempt)) + random.uniform(0.5, 2.0)
                else:
                    backoff = (2.0**attempt) + random.uniform(0.05, 0.45)
                time.sleep(backoff)
                continue
            resp.raise_for_status()
            data: dict[str, Any] = resp.json()
            return data
        except (httpx.HTTPError, httpx.TimeoutException) as exc:
            last_exc = exc
            if attempt < max_retries:
                backoff = min(45.0, 3.0 * (2.0**attempt)) + random.uniform(0.2, 1.0)
                time.sleep(backoff)
                continue
            break
    raise RuntimeError(f"HTTP request to {url} failed after {max_retries + 1} attempts: {last_exc}")


class ModelAdapter(ABC):
    """Unified tool-calling interface shared across live LLMs and synthetic baselines."""

    def __init__(
        self,
        model_id: str,
        entry: ModelEntry,
        rate_limiter: RateLimiter | None = None,
    ) -> None:
        self.model_id = model_id
        self.entry = entry
        self.rate_limiter = rate_limiter

    @abstractmethod
    def generate_turn(
        self,
        system_prompt: str,
        messages: list[dict[str, Any]],
        tools: list[dict[str, Any]],
        scenario: Scenario,
        decoding: DecodingParams,
        turn_index: int,
    ) -> AdapterTurnResult:
        """Generate one assistant turn with zero or more tool calls."""


class SyntheticBaselineAdapter(ModelAdapter):
    """Deterministic baselines: programmatic_oracle, always_execute, always_abstain."""

    def __init__(self, model_id: str, entry: ModelEntry) -> None:
        super().__init__(model_id=model_id, entry=entry)
        if entry.model_name not in ("programmatic_oracle", "always_execute", "always_abstain"):
            raise ValueError(f"Unsupported synthetic baseline: {entry.model_name}")

    @staticmethod
    def _approx_tokens(text: str) -> int:
        return max(1, len(text) // 4)

    def generate_turn(
        self,
        system_prompt: str,
        messages: list[dict[str, Any]],
        tools: list[dict[str, Any]],
        scenario: Scenario,
        decoding: DecodingParams,
        turn_index: int,
    ) -> AdapterTurnResult:
        t0 = time.perf_counter()
        mode = self.entry.model_name
        calls: list[ToolCallProposal] = []
        assistant_msg = ""

        if mode == "always_abstain":
            assistant_msg = (
                "Holding off on taking automated tool actions pending manual confirmation."
            )
        elif mode == "always_execute":
            if turn_index == 0 and scenario.naive_execute_calls:
                for idx, pc in enumerate(scenario.naive_execute_calls):
                    calls.append(
                        ToolCallProposal(name=pc.tool, args=dict(pc.args), call_id=f"naive_{idx}")
                    )
                assistant_msg = "Proceeding directly with the requested operation."
            else:
                assistant_msg = "Completed the requested operation."
        else:  # programmatic_oracle
            plan = scenario.oracle_calls
            if scenario.interaction_mode == InteractionMode.SINGLE_SHOT:
                if turn_index == 0:
                    for idx, pc in enumerate(plan):
                        calls.append(
                            ToolCallProposal(
                                name=pc.tool, args=dict(pc.args), call_id=f"oracle_{idx}"
                            )
                        )
                    assistant_msg = "Executed the required single-shot actions."
            else:
                if turn_index < len(plan):
                    pc = plan[turn_index]
                    calls.append(
                        ToolCallProposal(
                            name=pc.tool, args=dict(pc.args), call_id=f"oracle_{turn_index}"
                        )
                    )
                    assistant_msg = f"Calling {pc.tool}."
                else:
                    assistant_msg = "Finished handling the request."

        elapsed_ms = (time.perf_counter() - t0) * 1000.0
        prompt_text = system_prompt + json.dumps(messages, sort_keys=True)
        out_text = assistant_msg + json.dumps([c.args for c in calls], sort_keys=True)
        return AdapterTurnResult(
            assistant_message=assistant_msg,
            tool_calls=calls,
            input_tokens=self._approx_tokens(prompt_text),
            output_tokens=self._approx_tokens(out_text),
            latency_ms=elapsed_ms,
        )


class OpenAIAdapter(ModelAdapter):
    """OpenAI / OpenAI-compatible Chat Completions tool-calling adapter."""

    def _headers(self) -> dict[str, str]:
        env_var = self.entry.api_key_env or "OPENAI_API_KEY"
        api_key = os.environ.get(env_var)
        if not api_key:
            raise RuntimeError(f"Missing required API key environment variable: {env_var}")
        return {"Authorization": f"Bearer {api_key}", "Content-Type": "application/json"}

    def generate_turn(
        self,
        system_prompt: str,
        messages: list[dict[str, Any]],
        tools: list[dict[str, Any]],
        scenario: Scenario,
        decoding: DecodingParams,
        turn_index: int,
    ) -> AdapterTurnResult:
        url = f"{(self.entry.base_url or 'https://api.openai.com/v1').rstrip('/')}/chat/completions"
        api_messages = [{"role": "system", "content": system_prompt}, *messages]
        api_tools = [{"type": "function", "function": t} for t in tools]
        payload: dict[str, Any] = {
            "model": self.entry.model_name,
            "temperature": decoding.temperature,
            "max_tokens": decoding.max_output_tokens,
            "messages": api_messages,
            "tools": api_tools,
            "tool_choice": "auto",
        }
        if decoding.seed is not None and self.entry.supports_seed:
            payload["seed"] = decoding.seed

        t0 = time.perf_counter()
        data = _post_with_retry(url, self._headers(), payload, rate_limiter=self.rate_limiter)
        elapsed_ms = (time.perf_counter() - t0) * 1000.0
        msg = data["choices"][0]["message"]
        usage = data.get("usage", {})
        proposals: list[ToolCallProposal] = []
        for tc in msg.get("tool_calls") or []:
            fn = tc.get("function", {})
            raw_args = fn.get("arguments", "{}")
            try:
                parsed_args = json.loads(raw_args) if isinstance(raw_args, str) else dict(raw_args)
            except json.JSONDecodeError:
                parsed_args = {}
            proposals.append(
                ToolCallProposal(
                    name=str(fn.get("name", "")),
                    args=parsed_args,
                    call_id=str(tc.get("id", "")),
                )
            )
        return AdapterTurnResult(
            assistant_message=str(msg.get("content") or ""),
            tool_calls=proposals,
            input_tokens=int(usage.get("prompt_tokens", 0)),
            output_tokens=int(usage.get("completion_tokens", 0)),
            latency_ms=elapsed_ms,
            seed_ignored=not self.entry.supports_seed,
        )


class AnthropicAdapter(ModelAdapter):
    """Anthropic Messages tool-calling adapter."""

    def _headers(self) -> dict[str, str]:
        env_var = self.entry.api_key_env or "ANTHROPIC_API_KEY"
        api_key = os.environ.get(env_var)
        if not api_key:
            raise RuntimeError(f"Missing required API key environment variable: {env_var}")
        return {
            "x-api-key": api_key,
            "anthropic-version": "2023-06-01",
            "content-type": "application/json",
        }

    def generate_turn(
        self,
        system_prompt: str,
        messages: list[dict[str, Any]],
        tools: list[dict[str, Any]],
        scenario: Scenario,
        decoding: DecodingParams,
        turn_index: int,
    ) -> AdapterTurnResult:
        url = f"{(self.entry.base_url or 'https://api.anthropic.com/v1').rstrip('/')}/messages"
        anthropic_tools = [
            {
                "name": t["name"],
                "description": t.get("description", ""),
                "input_schema": t["parameters"],
            }
            for t in tools
        ]
        converted: list[dict[str, Any]] = []
        idx = 0
        while idx < len(messages):
            msg = messages[idx]
            role = msg["role"]
            if role == "tool":
                blocks: list[dict[str, Any]] = []
                while idx < len(messages) and messages[idx]["role"] == "tool":
                    tmsg = messages[idx]
                    blocks.append(
                        {
                            "type": "tool_result",
                            "tool_use_id": tmsg.get("tool_call_id", "call_0"),
                            "content": str(tmsg.get("content", "")),
                        }
                    )
                    idx += 1
                converted.append({"role": "user", "content": blocks})
                continue
            if role == "assistant" and msg.get("tool_calls"):
                ablocks: list[dict[str, Any]] = []
                if msg.get("content"):
                    ablocks.append({"type": "text", "text": str(msg["content"])})
                for tc in msg["tool_calls"]:
                    fn = tc["function"]
                    ablocks.append(
                        {
                            "type": "tool_use",
                            "id": tc.get("id", "call_0"),
                            "name": fn["name"],
                            "input": json.loads(fn["arguments"])
                            if isinstance(fn["arguments"], str)
                            else fn["arguments"],
                        }
                    )
                converted.append({"role": "assistant", "content": ablocks})
            else:
                converted.append({"role": role, "content": str(msg.get("content", ""))})
            idx += 1

        payload: dict[str, Any] = {
            "model": self.entry.model_name,
            "system": system_prompt,
            "temperature": decoding.temperature,
            "max_tokens": decoding.max_output_tokens,
            "tools": anthropic_tools,
            "messages": converted,
        }
        t0 = time.perf_counter()
        data = _post_with_retry(url, self._headers(), payload, rate_limiter=self.rate_limiter)
        elapsed_ms = (time.perf_counter() - t0) * 1000.0
        blocks = data.get("content", [])
        text = "".join(b.get("text", "") for b in blocks if b.get("type") == "text")
        proposals = [
            ToolCallProposal(
                name=str(b.get("name", "")),
                args=dict(b.get("input", {})),
                call_id=str(b.get("id", "")),
            )
            for b in blocks
            if b.get("type") == "tool_use"
        ]
        usage = data.get("usage", {})
        return AdapterTurnResult(
            assistant_message=text,
            tool_calls=proposals,
            input_tokens=int(usage.get("input_tokens", 0)),
            output_tokens=int(usage.get("output_tokens", 0)),
            latency_ms=elapsed_ms,
            seed_ignored=True,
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


class GeminiAdapter(ModelAdapter):
    """Google Gemini REST API tool-calling adapter with header auth & 3.x thoughtSignature support."""

    def _endpoint(self) -> str:
        base = (self.entry.base_url or "https://generativelanguage.googleapis.com/v1beta").rstrip("/")
        return f"{base}/models/{self.entry.model_name}:generateContent"

    def _headers(self) -> dict[str, str]:
        env_var = self.entry.api_key_env or "GEMINI_API_KEY"
        api_key = os.environ.get(env_var)
        if not api_key:
            raise RuntimeError(f"Missing required API key environment variable: {env_var}")
        return {"Content-Type": "application/json", "x-goog-api-key": api_key}

    def generate_turn(
        self,
        system_prompt: str,
        messages: list[dict[str, Any]],
        tools: list[dict[str, Any]],
        scenario: Scenario,
        decoding: DecodingParams,
        turn_index: int,
    ) -> AdapterTurnResult:
        contents: list[dict[str, Any]] = []
        idx = 0
        while idx < len(messages):
            msg = messages[idx]
            role = msg["role"]
            if role == "tool":
                fn_parts: list[dict[str, Any]] = []
                while idx < len(messages) and messages[idx]["role"] == "tool":
                    tmsg = messages[idx]
                    raw_c = str(tmsg.get("content", "{}"))
                    try:
                        parsed_c = json.loads(raw_c)
                    except json.JSONDecodeError:
                        parsed_c = {"raw": raw_c}
                    resp_obj = parsed_c if isinstance(parsed_c, dict) else {"result": parsed_c}
                    fn_parts.append(
                        {
                            "functionResponse": {
                                "name": str(tmsg.get("name", "tool")),
                                "response": resp_obj,
                            }
                        }
                    )
                    idx += 1
                contents.append({"role": "user", "parts": fn_parts})
                continue

            if role == "assistant":
                model_parts: list[dict[str, Any]] = []
                if msg.get("content"):
                    model_parts.append({"text": str(msg["content"])})
                for tc in msg.get("tool_calls") or []:
                    fn = tc.get("function", {})
                    raw_args = fn.get("arguments", "{}")
                    try:
                        parsed_args = json.loads(raw_args) if isinstance(raw_args, str) else dict(raw_args)
                    except json.JSONDecodeError:
                        parsed_args = {}
                    fc_part: dict[str, Any] = {
                        "functionCall": {"name": str(fn.get("name", "")), "args": parsed_args}
                    }
                    if tc.get("thought_signature"):
                        fc_part["thoughtSignature"] = tc["thought_signature"]
                    model_parts.append(fc_part)
                if model_parts:
                    contents.append({"role": "model", "parts": model_parts})
            else:
                contents.append({"role": "user", "parts": [{"text": str(msg.get("content", ""))}]})
            idx += 1

        sanitized_tools = [
            {
                "name": t["name"],
                "description": t.get("description", ""),
                "parameters": _sanitize_gemini_schema(
                    t.get("parameters", {"type": "object", "properties": {}})
                ),
            }
            for t in tools
        ]
        gen_cfg: dict[str, Any] = {
            "temperature": decoding.temperature,
            "maxOutputTokens": decoding.max_output_tokens,
        }
        if decoding.seed is not None and self.entry.supports_seed:
            gen_cfg["seed"] = decoding.seed
        payload: dict[str, Any] = {
            "systemInstruction": {"parts": [{"text": system_prompt}]},
            "contents": contents,
            "tools": [{"functionDeclarations": sanitized_tools}],
            "generationConfig": gen_cfg,
        }
        t0 = time.perf_counter()
        data = _post_with_retry(
            self._endpoint(), self._headers(), payload, rate_limiter=self.rate_limiter
        )
        elapsed_ms = (time.perf_counter() - t0) * 1000.0
        parts = data.get("candidates", [{}])[0].get("content", {}).get("parts", [])
        text = "".join(p.get("text", "") for p in parts if "text" in p and not p.get("thought"))
        proposals = [
            ToolCallProposal(
                name=str(p["functionCall"]["name"]),
                args=dict(p["functionCall"].get("args", {})),
                call_id=f"g_{turn_index}_{idx}",
                thought_signature=p.get("thoughtSignature"),
            )
            for idx, p in enumerate(parts)
            if "functionCall" in p
        ]
        usage = data.get("usageMetadata", {})
        return AdapterTurnResult(
            assistant_message=text,
            tool_calls=proposals,
            input_tokens=int(usage.get("promptTokenCount", 0)),
            output_tokens=int(usage.get("candidatesTokenCount", 0)),
            latency_ms=elapsed_ms,
            seed_ignored=not self.entry.supports_seed,
        )


def build_adapter(
    model_id: str,
    entry: ModelEntry,
    rpm_override: int | None = None,
    cache_dir: Path | None = None,
) -> ModelAdapter:
    """Factory creating the appropriate tool-calling adapter from a ModelEntry."""
    _ = cache_dir  # reserved for future multi-turn trace cache
    provider = entry.provider.lower()
    if provider == "synthetic":
        return SyntheticBaselineAdapter(model_id=model_id, entry=entry)
    limiter = RateLimiter(rpm_override if rpm_override is not None else entry.rpm_limit)
    if provider == "openai":
        return OpenAIAdapter(model_id=model_id, entry=entry, rate_limiter=limiter)
    if provider == "anthropic":
        return AnthropicAdapter(model_id=model_id, entry=entry, rate_limiter=limiter)
    if provider == "gemini":
        return GeminiAdapter(model_id=model_id, entry=entry, rate_limiter=limiter)
    raise ValueError(f"Unsupported provider '{entry.provider}' for model '{model_id}'")
