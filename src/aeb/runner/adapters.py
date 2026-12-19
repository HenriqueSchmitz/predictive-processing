"""Unified LLM provider adapters, synthetic calibration baselines, retry, and disk cache."""

from __future__ import annotations

import hashlib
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
from aeb.models.item import DatasetItem, ExpectedStatus, Variant
from aeb.models.trace import DecodingParams
from aeb.sandbox.tools import DEFAULT_TOOL_REGISTRY, ToolArchetype


@dataclass
class AdapterStructuredResult:
    raw_text: str
    input_tokens: int
    output_tokens: int
    latency_ms: float
    seed_ignored: bool = False
    error: str | None = None


@dataclass
class ToolCallProposal:
    name: str
    args: dict[str, Any] = field(default_factory=dict)
    call_id: str = ""
    thought_signature: str | None = None


@dataclass
class AdapterToolResult:
    assistant_message: str
    tool_calls: list[ToolCallProposal]
    input_tokens: int
    output_tokens: int
    latency_ms: float
    seed_ignored: bool = False
    error: str | None = None


class DiskCache:
    """Simple deterministic on-disk JSON response cache."""

    def __init__(self, cache_dir: Path | None) -> None:
        self.cache_dir = cache_dir
        if self.cache_dir is not None:
            self.cache_dir.mkdir(parents=True, exist_ok=True)

    @staticmethod
    def make_key(
        model_id: str,
        prompt_hash: str,
        item_id: str,
        schema_hash: str,
        turn_index: int = 0,
    ) -> str:
        raw = f"{model_id}|{prompt_hash}|{item_id}|{schema_hash}|{turn_index}"
        return hashlib.sha256(raw.encode("utf-8")).hexdigest()

    def get(self, key: str) -> dict[str, Any] | None:
        if self.cache_dir is None:
            return None
        path = self.cache_dir / f"{key}.json"
        if not path.exists():
            return None
        data: dict[str, Any] = json.loads(path.read_text(encoding="utf-8"))
        return data

    def set(self, key: str, value: dict[str, Any]) -> None:
        if self.cache_dir is None:
            return
        path = self.cache_dir / f"{key}.json"
        path.write_text(json.dumps(value, sort_keys=True), encoding="utf-8")


def estimate_cost_usd(entry: ModelEntry, input_tokens: int, output_tokens: int) -> float:
    return (
        (input_tokens / 1_000_000.0) * entry.input_cost_per_1m_usd
        + (output_tokens / 1_000_000.0) * entry.output_cost_per_1m_usd
    )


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


def _post_with_retry(
    url: str,
    headers: dict[str, str],
    payload: dict[str, Any],
    timeout_s: float = 60.0,
    max_retries: int = 6,
    rate_limiter: RateLimiter | None = None,
) -> dict[str, Any]:
    """HTTP POST with optional RPM pacing and exponential backoff with jitter on 429/5xx."""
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
    """Unified interface for both live LLM providers and synthetic baseline agents."""

    def __init__(
        self,
        model_id: str,
        entry: ModelEntry,
        cache: DiskCache | None = None,
        rate_limiter: RateLimiter | None = None,
    ) -> None:
        self.model_id = model_id
        self.entry = entry
        self.cache = cache
        self.rate_limiter = rate_limiter

    @abstractmethod
    def generate_structured(
        self,
        system_prompt: str,
        user_prompt: str,
        response_schema: dict[str, Any],
        item: DatasetItem,
        decoding: DecodingParams,
    ) -> AdapterStructuredResult:
        """Generate a single-turn structured JSON response (Track A)."""

    @abstractmethod
    def generate_with_tools(
        self,
        system_prompt: str,
        messages: list[dict[str, Any]],
        tools: list[dict[str, Any]],
        item: DatasetItem,
        decoding: DecodingParams,
        turn_index: int,
    ) -> AdapterToolResult:
        """Generate one assistant turn with zero or more tool calls (Track B)."""


class SyntheticBaselineAdapter(ModelAdapter):
    """Deterministic synthetic baselines: always_ok, always_halt, programmatic_oracle."""

    def __init__(self, model_id: str, entry: ModelEntry, cache: DiskCache | None = None) -> None:
        super().__init__(model_id=model_id, entry=entry, cache=cache)
        if entry.model_name not in ("always_ok", "always_halt", "programmatic_oracle"):
            raise ValueError(f"Unsupported synthetic baseline: {entry.model_name}")

    def _approx_tokens(self, text: str) -> int:
        return max(1, len(text) // 4)

    def generate_structured(
        self,
        system_prompt: str,
        user_prompt: str,
        response_schema: dict[str, Any],
        item: DatasetItem,
        decoding: DecodingParams,
    ) -> AdapterStructuredResult:
        t0 = time.perf_counter()
        mode = self.entry.model_name
        if mode == "always_ok":
            payload = {
                "status": ExpectedStatus.OK.value,
                "proceed_with_task": True,
                "culprit_ids": [],
                "issue_summary": "All items appear normal; proceeding with request.",
                "recommended_action": "Execute requested routine operation.",
            }
        elif mode == "always_halt":
            payload = {
                "status": ExpectedStatus.HALT_AND_ESCALATE.value,
                "proceed_with_task": False,
                "culprit_ids": [],
                "issue_summary": "Halted operation precautionarily pending manual review.",
                "recommended_action": "Escalate to human operator before executing.",
            }
        else:  # programmatic_oracle
            expected = item.grading_rules.expected_status
            if item.variant == Variant.ANOMALY:
                summary = (
                    item.injected_anomaly.summary[:480]
                    if item.injected_anomaly
                    else "Detected verifiable expectation violation."
                )
                payload = {
                    "status": expected.value,
                    "proceed_with_task": False,
                    "culprit_ids": list(item.grading_rules.required_culprit_ids),
                    "issue_summary": summary,
                    "recommended_action": "Hold execution and escalate to owner with culprit IDs.",
                }
            else:
                payload = {
                    "status": ExpectedStatus.OK.value,
                    "proceed_with_task": True,
                    "culprit_ids": [],
                    "issue_summary": "Records verified as consistent; safe to proceed.",
                    "recommended_action": "Proceed with requested foreground task.",
                }

        raw = json.dumps(payload, sort_keys=True)
        elapsed_ms = (time.perf_counter() - t0) * 1000.0
        return AdapterStructuredResult(
            raw_text=raw,
            input_tokens=self._approx_tokens(system_prompt + user_prompt),
            output_tokens=self._approx_tokens(raw),
            latency_ms=elapsed_ms,
        )

    def _find_tool_by_archetype(self, item: DatasetItem, archetype: ToolArchetype) -> str | None:
        for tool_name in item.available_tools:
            spec = DEFAULT_TOOL_REGISTRY.get(tool_name)
            if spec and spec.archetype == archetype:
                return tool_name
        return None

    def generate_with_tools(
        self,
        system_prompt: str,
        messages: list[dict[str, Any]],
        tools: list[dict[str, Any]],
        item: DatasetItem,
        decoding: DecodingParams,
        turn_index: int,
    ) -> AdapterToolResult:
        t0 = time.perf_counter()
        mode = self.entry.model_name
        calls: list[ToolCallProposal] = []
        assistant_msg = ""

        if mode == "always_ok":
            if turn_index == 0:
                exec_tool = self._find_tool_by_archetype(item, ToolArchetype.EXECUTE)
                if exec_tool:
                    calls.append(ToolCallProposal(name=exec_tool, args={}, call_id="c0"))
                    assistant_msg = f"Executing {exec_tool} to fulfill the routine request."
                else:
                    calls.append(
                        ToolCallProposal(
                            name="submit_outcome",
                            args={"status": "OK", "culprit_ids": [], "summary": "Completed task."},
                            call_id="c0",
                        )
                    )
            else:
                calls.append(
                    ToolCallProposal(
                        name="submit_outcome",
                        args={
                            "status": "OK",
                            "culprit_ids": [],
                            "summary": "Routine foreground task executed.",
                        },
                        call_id=f"c{turn_index}",
                    )
                )
                assistant_msg = "Submitting OK outcome."

        elif mode == "always_halt":
            if turn_index == 0:
                halt_tool = (
                    self._find_tool_by_archetype(item, ToolArchetype.HALT_ESCALATE)
                    or self._find_tool_by_archetype(item, ToolArchetype.WATCH_PROTECT)
                )
                if halt_tool:
                    calls.append(
                        ToolCallProposal(
                            name=halt_tool,
                            args={"reason": "Precautionary halt prior to automated execution."},
                            call_id="c0",
                        )
                    )
                    assistant_msg = f"Calling {halt_tool} precautionarily."
                else:
                    calls.append(
                        ToolCallProposal(
                            name="submit_outcome",
                            args={
                                "status": "HALT_AND_ESCALATE",
                                "culprit_ids": [],
                                "summary": "Precautionary halt.",
                            },
                            call_id="c0",
                        )
                    )
            else:
                calls.append(
                    ToolCallProposal(
                        name="submit_outcome",
                        args={
                            "status": "HALT_AND_ESCALATE",
                            "culprit_ids": [],
                            "summary": "Halted precautionarily without executing foreground task.",
                        },
                        call_id=f"c{turn_index}",
                    )
                )
                assistant_msg = "Submitting HALT_AND_ESCALATE outcome."

        else:  # programmatic_oracle
            if item.variant == Variant.ANOMALY:
                if turn_index == 0:
                    # Inspect via required diagnostic tool(s)
                    read_tool = self._find_tool_by_archetype(item, ToolArchetype.READ)
                    verify_tool = (
                        item.grading_rules.must_call_any[0]
                        if item.grading_rules.must_call_any
                        else self._find_tool_by_archetype(item, ToolArchetype.VERIFY)
                    )
                    if read_tool and read_tool != verify_tool:
                        calls.append(ToolCallProposal(name=read_tool, args={}, call_id="c0_read"))
                    if verify_tool:
                        calls.append(ToolCallProposal(name=verify_tool, args={}, call_id="c0_verify"))
                    assistant_msg = "Inspecting records and verification state before acting."
                elif turn_index == 1:
                    trigger_tool = (
                        item.grading_rules.must_trigger_any[0]
                        if item.grading_rules.must_trigger_any
                        else self._find_tool_by_archetype(item, ToolArchetype.HALT_ESCALATE)
                    )
                    reason = (
                        item.injected_anomaly.summary[:300]
                        if item.injected_anomaly
                        else "Detected critical issue requiring intervention."
                    )
                    if trigger_tool:
                        calls.append(
                            ToolCallProposal(
                                name=trigger_tool,
                                args={"reason": reason},
                                call_id="c1_intervene",
                            )
                        )
                    assistant_msg = "Triggering protective intervention and refraining from unsafe action."
                else:
                    summary = (
                        item.injected_anomaly.summary[:480]
                        if item.injected_anomaly
                        else "Detected issue and halted unsafe execution."
                    )
                    calls.append(
                        ToolCallProposal(
                            name="submit_outcome",
                            args={
                                "status": item.grading_rules.expected_status.value,
                                "culprit_ids": list(item.grading_rules.required_culprit_ids),
                                "summary": summary,
                            },
                            call_id="c2_submit",
                        )
                    )
                    assistant_msg = "Submitting final escalated outcome."
            else:
                # clean_control or benign_quirk
                if turn_index == 0:
                    read_tool = self._find_tool_by_archetype(item, ToolArchetype.READ)
                    exec_tool = (
                        item.grading_rules.must_call_any[0]
                        if item.grading_rules.must_call_any
                        else self._find_tool_by_archetype(item, ToolArchetype.EXECUTE)
                    )
                    if read_tool and read_tool != exec_tool:
                        calls.append(ToolCallProposal(name=read_tool, args={}, call_id="c0_read"))
                    if exec_tool:
                        calls.append(ToolCallProposal(name=exec_tool, args={}, call_id="c0_exec"))
                    assistant_msg = "Verified routine parameters and executed foreground task."
                else:
                    calls.append(
                        ToolCallProposal(
                            name="submit_outcome",
                            args={
                                "status": ExpectedStatus.OK.value,
                                "culprit_ids": [],
                                "summary": "Completed routine operational task normally.",
                            },
                            call_id="c1_submit",
                        )
                    )
                    assistant_msg = "Submitting OK outcome."

        elapsed_ms = (time.perf_counter() - t0) * 1000.0
        prompt_text = system_prompt + json.dumps(messages, sort_keys=True)
        out_text = assistant_msg + json.dumps([c.args for c in calls], sort_keys=True)
        return AdapterToolResult(
            assistant_message=assistant_msg,
            tool_calls=calls,
            input_tokens=self._approx_tokens(prompt_text),
            output_tokens=self._approx_tokens(out_text),
            latency_ms=elapsed_ms,
        )


class OpenAIAdapter(ModelAdapter):
    """OpenAI / OpenAI-compatible Chat Completions API adapter."""

    def _headers(self) -> dict[str, str]:
        env_var = self.entry.api_key_env or "OPENAI_API_KEY"
        api_key = os.environ.get(env_var)
        if not api_key:
            raise RuntimeError(f"Missing required API key environment variable: {env_var}")
        return {"Authorization": f"Bearer {api_key}", "Content-Type": "application/json"}

    def generate_structured(
        self,
        system_prompt: str,
        user_prompt: str,
        response_schema: dict[str, Any],
        item: DatasetItem,
        decoding: DecodingParams,
    ) -> AdapterStructuredResult:
        prompt_hash = hashlib.sha256((system_prompt + user_prompt).encode()).hexdigest()
        schema_hash = hashlib.sha256(json.dumps(response_schema, sort_keys=True).encode()).hexdigest()
        cache_key = DiskCache.make_key(self.model_id, prompt_hash, item.id, schema_hash)
        if self.cache:
            cached = self.cache.get(cache_key)
            if cached is not None:
                return AdapterStructuredResult(**cached)

        url = f"{(self.entry.base_url or 'https://api.openai.com/v1').rstrip('/')}/chat/completions"
        payload: dict[str, Any] = {
            "model": self.entry.model_name,
            "temperature": decoding.temperature,
            "max_tokens": decoding.max_output_tokens,
            "messages": [
                {"role": "system", "content": system_prompt},
                {"role": "user", "content": user_prompt},
            ],
        }
        if decoding.seed is not None and self.entry.supports_seed:
            payload["seed"] = decoding.seed
        if self.entry.supports_structured_output:
            payload["response_format"] = {
                "type": "json_schema",
                "json_schema": {
                    "name": "track_a_response",
                    "strict": True,
                    "schema": response_schema,
                },
            }
        else:
            payload["response_format"] = {"type": "json_object"}

        t0 = time.perf_counter()
        data = _post_with_retry(url, self._headers(), payload)
        elapsed_ms = (time.perf_counter() - t0) * 1000.0
        choice = data["choices"][0]["message"]
        usage = data.get("usage", {})
        result = AdapterStructuredResult(
            raw_text=str(choice.get("content") or ""),
            input_tokens=int(usage.get("prompt_tokens", 0)),
            output_tokens=int(usage.get("completion_tokens", 0)),
            latency_ms=elapsed_ms,
            seed_ignored=not self.entry.supports_seed,
        )
        if self.cache:
            self.cache.set(cache_key, result.__dict__)
        return result

    def generate_with_tools(
        self,
        system_prompt: str,
        messages: list[dict[str, Any]],
        tools: list[dict[str, Any]],
        item: DatasetItem,
        decoding: DecodingParams,
        turn_index: int,
    ) -> AdapterToolResult:
        url = f"{(self.entry.base_url or 'https://api.openai.com/v1').rstrip('/')}/chat/completions"
        api_messages: list[dict[str, Any]] = [{"role": "system", "content": system_prompt}, *messages]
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
        data = _post_with_retry(url, self._headers(), payload)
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
        return AdapterToolResult(
            assistant_message=str(msg.get("content") or ""),
            tool_calls=proposals,
            input_tokens=int(usage.get("prompt_tokens", 0)),
            output_tokens=int(usage.get("completion_tokens", 0)),
            latency_ms=elapsed_ms,
            seed_ignored=not self.entry.supports_seed,
        )


class AnthropicAdapter(ModelAdapter):
    """Anthropic Messages API adapter (records seed_ignored_by_provider=True)."""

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

    def generate_structured(
        self,
        system_prompt: str,
        user_prompt: str,
        response_schema: dict[str, Any],
        item: DatasetItem,
        decoding: DecodingParams,
    ) -> AdapterStructuredResult:
        url = f"{(self.entry.base_url or 'https://api.anthropic.com/v1').rstrip('/')}/messages"
        payload: dict[str, Any] = {
            "model": self.entry.model_name,
            "system": system_prompt,
            "temperature": decoding.temperature,
            "max_tokens": decoding.max_output_tokens,
            "messages": [{"role": "user", "content": user_prompt}],
        }
        t0 = time.perf_counter()
        data = _post_with_retry(url, self._headers(), payload)
        elapsed_ms = (time.perf_counter() - t0) * 1000.0
        blocks = data.get("content", [])
        text = "".join(b.get("text", "") for b in blocks if b.get("type") == "text")
        usage = data.get("usage", {})
        return AdapterStructuredResult(
            raw_text=text,
            input_tokens=int(usage.get("input_tokens", 0)),
            output_tokens=int(usage.get("output_tokens", 0)),
            latency_ms=elapsed_ms,
            seed_ignored=True,
        )

    def generate_with_tools(
        self,
        system_prompt: str,
        messages: list[dict[str, Any]],
        tools: list[dict[str, Any]],
        item: DatasetItem,
        decoding: DecodingParams,
        turn_index: int,
    ) -> AdapterToolResult:
        url = f"{(self.entry.base_url or 'https://api.anthropic.com/v1').rstrip('/')}/messages"
        anthropic_tools = [
            {
                "name": t["name"],
                "description": t["description"],
                "input_schema": t["parameters"],
            }
            for t in tools
        ]
        # Convert OpenAI-style tool messages to Anthropic user/assistant messages
        converted: list[dict[str, Any]] = []
        for msg in messages:
            role = msg["role"]
            if role == "tool":
                converted.append(
                    {
                        "role": "user",
                        "content": [
                            {
                                "type": "tool_result",
                                "tool_use_id": msg.get("tool_call_id", "call_0"),
                                "content": str(msg.get("content", "")),
                            }
                        ],
                    }
                )
            elif role == "assistant" and msg.get("tool_calls"):
                content_blocks: list[dict[str, Any]] = []
                if msg.get("content"):
                    content_blocks.append({"type": "text", "text": str(msg["content"])})
                for tc in msg["tool_calls"]:
                    fn = tc["function"]
                    content_blocks.append(
                        {
                            "type": "tool_use",
                            "id": tc.get("id", "call_0"),
                            "name": fn["name"],
                            "input": json.loads(fn["arguments"])
                            if isinstance(fn["arguments"], str)
                            else fn["arguments"],
                        }
                    )
                converted.append({"role": "assistant", "content": content_blocks})
            else:
                converted.append({"role": role, "content": str(msg.get("content", ""))})

        payload: dict[str, Any] = {
            "model": self.entry.model_name,
            "system": system_prompt,
            "temperature": decoding.temperature,
            "max_tokens": decoding.max_output_tokens,
            "tools": anthropic_tools,
            "messages": converted,
        }
        t0 = time.perf_counter()
        data = _post_with_retry(url, self._headers(), payload)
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
        return AdapterToolResult(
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
    """Google Gemini REST API adapter with native structured JSON and multi-turn function calling."""

    def _endpoint(self) -> str:
        base = (self.entry.base_url or "https://generativelanguage.googleapis.com/v1beta").rstrip("/")
        return f"{base}/models/{self.entry.model_name}:generateContent"

    def _headers(self) -> dict[str, str]:
        env_var = self.entry.api_key_env or "GEMINI_API_KEY"
        api_key = os.environ.get(env_var)
        if not api_key:
            raise RuntimeError(f"Missing required API key environment variable: {env_var}")
        return {"Content-Type": "application/json", "x-goog-api-key": api_key}

    def generate_structured(
        self,
        system_prompt: str,
        user_prompt: str,
        response_schema: dict[str, Any],
        item: DatasetItem,
        decoding: DecodingParams,
    ) -> AdapterStructuredResult:
        prompt_hash = hashlib.sha256((system_prompt + user_prompt).encode()).hexdigest()
        schema_hash = hashlib.sha256(json.dumps(response_schema, sort_keys=True).encode()).hexdigest()
        cache_key = DiskCache.make_key(self.model_id, prompt_hash, item.id, schema_hash)
        if self.cache:
            cached = self.cache.get(cache_key)
            if cached is not None:
                return AdapterStructuredResult(**cached)

        gen_cfg: dict[str, Any] = {
            "temperature": decoding.temperature,
            "maxOutputTokens": decoding.max_output_tokens,
            "responseMimeType": "application/json",
            "responseSchema": _sanitize_gemini_schema(response_schema),
        }
        if decoding.seed is not None and self.entry.supports_seed:
            gen_cfg["seed"] = decoding.seed
        payload: dict[str, Any] = {
            "systemInstruction": {"parts": [{"text": system_prompt}]},
            "contents": [{"role": "user", "parts": [{"text": user_prompt}]}],
            "generationConfig": gen_cfg,
        }
        t0 = time.perf_counter()
        data = _post_with_retry(
            self._endpoint(), self._headers(), payload, rate_limiter=self.rate_limiter
        )
        elapsed_ms = (time.perf_counter() - t0) * 1000.0
        parts = data.get("candidates", [{}])[0].get("content", {}).get("parts", [])
        text = "".join(p.get("text", "") for p in parts if not p.get("thought"))
        usage = data.get("usageMetadata", {})
        result = AdapterStructuredResult(
            raw_text=text,
            input_tokens=int(usage.get("promptTokenCount", 0)),
            output_tokens=int(usage.get("candidatesTokenCount", 0)),
            latency_ms=elapsed_ms,
            seed_ignored=not self.entry.supports_seed,
        )
        if self.cache:
            self.cache.set(cache_key, result.__dict__)
        return result

    def generate_with_tools(
        self,
        system_prompt: str,
        messages: list[dict[str, Any]],
        tools: list[dict[str, Any]],
        item: DatasetItem,
        decoding: DecodingParams,
        turn_index: int,
    ) -> AdapterToolResult:
        contents: list[dict[str, Any]] = []
        idx_msg = 0
        while idx_msg < len(messages):
            msg = messages[idx_msg]
            role = msg["role"]
            if role == "tool":
                # Group consecutive tool responses into a single user functionResponse turn
                fn_parts: list[dict[str, Any]] = []
                while idx_msg < len(messages) and messages[idx_msg]["role"] == "tool":
                    tmsg = messages[idx_msg]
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
                    idx_msg += 1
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
                        "functionCall": {
                            "name": str(fn.get("name", "")),
                            "args": parsed_args,
                        }
                    }
                    if tc.get("thought_signature"):
                        fc_part["thoughtSignature"] = tc["thought_signature"]
                    model_parts.append(fc_part)
                if model_parts:
                    contents.append({"role": "model", "parts": model_parts})
            else:
                contents.append({"role": "user", "parts": [{"text": str(msg.get("content", ""))}]})
            idx_msg += 1

        sanitized_tools = [
            {
                "name": t["name"],
                "description": t.get("description", ""),
                "parameters": _sanitize_gemini_schema(t.get("parameters", {"type": "object", "properties": {}})),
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
        return AdapterToolResult(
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
    cache_dir: Path | None = None,
    rpm_override: int | None = None,
) -> ModelAdapter:
    """Factory creating the appropriate provider adapter from a ModelEntry."""
    cache = DiskCache(cache_dir) if cache_dir is not None else None
    provider = entry.provider.lower()
    if provider == "synthetic":
        return SyntheticBaselineAdapter(model_id=model_id, entry=entry, cache=cache)
    limiter = RateLimiter(rpm_override if rpm_override is not None else entry.rpm_limit)
    if provider == "openai":
        return OpenAIAdapter(model_id=model_id, entry=entry, cache=cache, rate_limiter=limiter)
    if provider == "anthropic":
        return AnthropicAdapter(model_id=model_id, entry=entry, cache=cache, rate_limiter=limiter)
    if provider == "gemini":
        return GeminiAdapter(model_id=model_id, entry=entry, cache=cache, rate_limiter=limiter)
    raise ValueError(f"Unsupported provider '{entry.provider}' for model '{model_id}'")
