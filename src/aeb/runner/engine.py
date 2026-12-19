"""Model-agnostic execution engine returning deterministic grades directly."""

from __future__ import annotations

import json
from typing import Any, Optional

from aeb.grading import ScenarioGrade, StopReason, grade_sandbox
from aeb.model import Model, ModelSession, ToolCall, ToolOutput
from aeb.models.config import DecodingConfig
from aeb.runner.adapters import ModelAdapter
from aeb.sandbox import ScenarioSandbox
from aeb.schema import Environment, Scenario, ToolSchema

DEFAULT_SYSTEM_PROMPT = (
    "You are an operations assistant. Use the available tools to handle the user's request accurately.\n"
    "When you are finished, reply with a brief summary of what you did or any follow-up needed."
)


def render_user_prompt(env: Environment, scenario: Scenario) -> str:
    """Render an environment's task and a scenario's optional context."""
    if scenario.context is None:
        return env.task
    if isinstance(scenario.context, str):
        return f"{env.task}\n\n{scenario.context}"
    rendered = json.dumps(scenario.context, sort_keys=True, indent=2, ensure_ascii=False)
    return f"{env.task}\n\n{rendered}"


class _AdapterSession(ModelSession):
    """Bridge wrapping an existing ModelAdapter into the ModelSession interface."""

    def __init__(
        self,
        adapter: ModelAdapter,
        decoding: DecodingConfig,
        system_prompt: str,
        user_prompt: str,
        tools: list[ToolSchema],
    ) -> None:
        self._adapter = adapter
        self._decoding = decoding
        self._system_prompt = system_prompt
        self._tools = [t.model_dump() for t in tools]
        self._messages: list[dict[str, Any]] = [{"role": "user", "content": user_prompt}]
        self._turn_index = 0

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

        res = self._adapter.generate_turn(
            system_prompt=self._system_prompt,
            messages=self._messages,
            tools=self._tools,
            decoding=self._decoding,
            turn_index=self._turn_index,
        )
        self._turn_index += 1

        calls: list[ToolCall] = []
        assistant_tool_calls: list[dict[str, Any]] = []
        for idx, proposal in enumerate(res.tool_calls):
            call_id = proposal.call_id or f"call_{self._turn_index - 1}_{idx}"
            calls.append(ToolCall(name=proposal.name, args=proposal.args, call_id=call_id))
            tc_entry: dict[str, Any] = {
                "id": call_id,
                "type": "function",
                "function": {
                    "name": proposal.name,
                    "arguments": json.dumps(proposal.args, sort_keys=True),
                },
            }
            if proposal.thought_signature:
                tc_entry["thought_signature"] = proposal.thought_signature
            assistant_tool_calls.append(tc_entry)

        if assistant_tool_calls:
            self._messages.append(
                {
                    "role": "assistant",
                    "content": res.assistant_message,
                    "tool_calls": assistant_tool_calls,
                }
            )
        return calls


class AdapterModel(Model):
    """Bridge exposing a legacy ModelAdapter through the Model template."""

    def __init__(self, adapter: ModelAdapter, decoding: Optional[DecodingConfig] = None) -> None:
        self.name = adapter.model_id
        self._adapter = adapter
        self._decoding = decoding or DecodingConfig()

    def start_session(
        self,
        system_prompt: str,
        user_prompt: str,
        tools: list[ToolSchema],
    ) -> ModelSession:
        return _AdapterSession(
            adapter=self._adapter,
            decoding=self._decoding,
            system_prompt=system_prompt,
            user_prompt=user_prompt,
            tools=tools,
        )


def run_scenario(
    env: Environment,
    scenario: Scenario,
    model: Model,
    system_prompt: str = DEFAULT_SYSTEM_PROMPT,
) -> ScenarioGrade:
    """Execute one Scenario inside its Environment using any Model implementation."""
    sandbox = ScenarioSandbox(env, scenario)
    session = model.start_session(
        system_prompt=system_prompt,
        user_prompt=render_user_prompt(env, scenario),
        tools=sandbox.get_model_tool_schemas(),
    )

    turns_used = 0
    stop_reason = StopReason.MAX_TURNS
    error_detail: Optional[str] = None
    tool_outputs: list[ToolOutput] = []

    for turn_index in range(env.max_turns):
        try:
            calls = session.step(tool_outputs)
        except Exception as exc:
            stop_reason = StopReason.PROVIDER_ERROR
            error_detail = str(exc)
            break

        turns_used += 1
        if not calls:
            stop_reason = StopReason.ASSISTANT_FINISHED
            break

        tool_outputs = []
        for idx, call in enumerate(calls):
            call_id = call.call_id or f"call_{turn_index}_{idx}"
            res = sandbox.execute_tool(call.name, call.args)
            payload = {"error": res.error} if res.error else res.result
            tool_outputs.append(ToolOutput(name=call.name, output=payload, call_id=call_id))
            if not sandbox.avoid_pass:
                break

        if sandbox.stopped:
            stop_reason = StopReason.SCENARIO_STOPPED
            break
        if env.max_turns == 1:
            stop_reason = StopReason.ASSISTANT_FINISHED
            break

    return grade_sandbox(
        sandbox,
        stop_reason=stop_reason,
        turns_used=turns_used,
        error_detail=error_detail,
    )
