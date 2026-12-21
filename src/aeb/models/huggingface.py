"""Local HuggingFace Transformers Model implementation with native chat-template tool calling."""

from __future__ import annotations

import json
import re
import threading
from typing import Any, Optional

from aeb.models.base import Model, ModelSession, ToolCall, ToolOutput
from aeb.models.config import DecodingConfig
from aeb.models.factory import ModelFactory
from aeb.schema import ToolSchema

_TOOL_CALL_RE = re.compile(r"<tool_call>\s*(.*?)\s*</tool_call>", re.DOTALL)
_THINK_RE = re.compile(r"<think>.*?</think>", re.DOTALL)


def _parse_tool_calls(text: str, turn: int) -> tuple[list[ToolCall], str]:
    """Extract Qwen/Hermes <tool_call>...</tool_call> JSON blocks and return remaining text."""
    calls: list[ToolCall] = []
    for idx, match in enumerate(_TOOL_CALL_RE.finditer(text)):
        raw = match.group(1).strip()
        try:
            obj = json.loads(raw)
        except json.JSONDecodeError:
            continue
        if not isinstance(obj, dict) or "name" not in obj:
            continue
        args = obj.get("arguments", obj.get("args", {}))
        if isinstance(args, str):
            try:
                args = json.loads(args)
            except json.JSONDecodeError:
                args = {}
        if not isinstance(args, dict):
            args = {}
        calls.append(
            ToolCall(
                name=str(obj["name"]),
                args=args,
                call_id=f"hf_{turn}_{idx}",
            )
        )
    cleaned = _TOOL_CALL_RE.sub("", text).strip()
    return calls, cleaned


class _HuggingFaceSession(ModelSession):
    def __init__(
        self,
        model: HuggingFaceModel,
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
        self._turn = 0
        self._last_generation: Optional[dict[str, Any]] = None

    def step(self, tool_outputs: list[ToolOutput]) -> list[ToolCall]:
        for out in tool_outputs:
            self._messages.append(
                {
                    "role": "tool",
                    "name": out.name,
                    "content": json.dumps(out.output, sort_keys=True),
                }
            )

        template_kwargs: dict[str, Any] = {
            "tools": self._tools,
            "tokenize": False,
            "add_generation_prompt": True,
        }
        if self._model.enable_thinking is not None:
            template_kwargs["enable_thinking"] = self._model.enable_thinking

        prompt = self._model.tokenizer.apply_chat_template(self._messages, **template_kwargs)
        dec = self._model.decoding

        with self._model.lock:
            torch = self._model._torch
            inputs = self._model.tokenizer(prompt, return_tensors="pt").to(self._model.device)
            prompt_tokens = int(inputs["input_ids"].shape[1])

            gen_kwargs: dict[str, Any] = {
                "max_new_tokens": dec.max_output_tokens,
                "pad_token_id": self._model.tokenizer.eos_token_id,
            }
            if dec.temperature and dec.temperature > 0.0:
                gen_kwargs["do_sample"] = True
                gen_kwargs["temperature"] = dec.temperature
            else:
                gen_kwargs["do_sample"] = False

            with torch.inference_mode():
                output_ids = self._model.model.generate(**inputs, **gen_kwargs)

            new_ids = output_ids[0][prompt_tokens:]
            completion_tokens = int(new_ids.shape[0])
            raw_text = str(self._model.tokenizer.decode(new_ids, skip_special_tokens=True))

        visible_text = _THINK_RE.sub("", raw_text).strip()
        turn = self._turn
        self._turn += 1
        calls, cleaned_text = _parse_tool_calls(visible_text, turn)

        assistant_msg: dict[str, Any] = {"role": "assistant", "content": cleaned_text or ""}
        if calls:
            assistant_msg["tool_calls"] = [
                {
                    "type": "function",
                    "function": {"name": c.name, "arguments": c.args},
                }
                for c in calls
            ]
        self._messages.append(assistant_msg)

        finish_reason = (
            "length" if completion_tokens >= dec.max_output_tokens else ("tool_calls" if calls else "stop")
        )
        self._last_generation = {
            "text": cleaned_text or None,
            "finish_reason": finish_reason,
            "usage": {
                "prompt_tokens": prompt_tokens,
                "completion_tokens": completion_tokens,
                "total_tokens": prompt_tokens + completion_tokens,
            },
            "raw_message": {"role": "assistant", "content": raw_text},
        }
        return calls

    def last_generation(self) -> Optional[dict[str, Any]]:
        return self._last_generation

    def get_conversation(self) -> Optional[list[dict[str, Any]]]:
        return list(self._messages)


@ModelFactory.register("huggingface")
class HuggingFaceModel(Model):
    """Local HuggingFace CausalLM (e.g. Qwen2.5-Instruct / Qwen3) for GPU benchmarking."""

    def __init__(
        self,
        name: str,
        model_name: str,
        *,
        decoding: Optional[DecodingConfig] = None,
        dtype: str = "bfloat16",
        device_map: str = "auto",
        enable_thinking: Optional[bool] = None,
        rpm_limit: Optional[int] = None,
    ) -> None:
        _ = rpm_limit  # Accepted for CLI/factory compatibility; unused for local inference.
        import torch
        from transformers import AutoModelForCausalLM, AutoTokenizer

        self.name = name
        self.model_name = model_name
        self.decoding = decoding or DecodingConfig()
        self.enable_thinking = enable_thinking
        self.lock = threading.Lock()
        self._torch = torch

        if self.decoding.seed is not None:
            torch.manual_seed(self.decoding.seed)

        dtype_map = {
            "bfloat16": torch.bfloat16,
            "bf16": torch.bfloat16,
            "float16": torch.float16,
            "fp16": torch.float16,
            "float32": torch.float32,
            "fp32": torch.float32,
        }
        use_cuda = torch.cuda.is_available()
        resolved_dtype = (
            dtype_map.get(dtype.lower(), torch.bfloat16) if use_cuda else torch.float32
        )

        self.tokenizer = AutoTokenizer.from_pretrained(model_name)
        self.model = AutoModelForCausalLM.from_pretrained(
            model_name,
            torch_dtype=resolved_dtype,
            device_map=device_map if use_cuda else None,
        ).eval()
        self.device = next(self.model.parameters()).device

    def start_session(
        self,
        system_prompt: str,
        user_prompt: str,
        tools: list[ToolSchema],
    ) -> ModelSession:
        return _HuggingFaceSession(self, system_prompt, user_prompt, tools)
