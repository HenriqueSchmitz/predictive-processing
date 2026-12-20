"""Model-agnostic execution loop returning deterministic grades directly."""

from __future__ import annotations

import json
import time
from datetime import UTC, datetime
from typing import Any, Optional, Union

from aeb.grading import ScenarioGrade, StopReason, grade_sandbox
from aeb.models import Model, ModelFactory, ToolOutput
from aeb.sandbox import ScenarioSandbox
from aeb.schema import Environment, Scenario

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


def run_scenario_with_trace(
    env: Environment,
    scenario: Scenario,
    model: Union[Model, str],
    system_prompt: str = DEFAULT_SYSTEM_PROMPT,
) -> tuple[ScenarioGrade, dict[str, Any]]:
    """Execute one Scenario and return both its ScenarioGrade and full execution trace."""
    started_at = datetime.now(UTC).isoformat()
    t0 = time.monotonic()

    resolved_model = ModelFactory.create(model)
    sandbox = ScenarioSandbox(env, scenario)
    user_prompt = render_user_prompt(env, scenario)
    tool_schemas = sandbox.get_model_tool_schemas()
    session = resolved_model.start_session(
        system_prompt=system_prompt,
        user_prompt=user_prompt,
        tools=tool_schemas,
    )

    turns_used = 0
    stop_reason = StopReason.MAX_TURNS
    error_detail: Optional[str] = None
    tool_outputs: list[ToolOutput] = []
    trace_turns: list[dict[str, Any]] = []

    for turn_index in range(env.max_turns):
        input_outputs_dump = [
            {"call_id": out.call_id, "name": out.name, "output": out.output}
            for out in tool_outputs
        ]
        try:
            calls = session.step(tool_outputs)
        except Exception as exc:
            stop_reason = StopReason.PROVIDER_ERROR
            error_detail = str(exc)
            trace_turns.append(
                {
                    "turn_index": turn_index,
                    "input_tool_outputs": input_outputs_dump,
                    "error": error_detail,
                    "model_generation": session.last_generation(),
                    "tool_calls": [],
                    "tool_executions": [],
                }
            )
            break

        turns_used += 1
        calls_dump = [
            {"call_id": c.call_id, "name": c.name, "args": c.args}
            for c in calls
        ]
        model_gen = session.last_generation()

        if not calls:
            stop_reason = StopReason.ASSISTANT_FINISHED
            trace_turns.append(
                {
                    "turn_index": turn_index,
                    "input_tool_outputs": input_outputs_dump,
                    "model_generation": model_gen,
                    "tool_calls": [],
                    "tool_executions": [],
                }
            )
            break

        tool_outputs = []
        tool_executions: list[dict[str, Any]] = []
        for idx, call in enumerate(calls):
            call_id = call.call_id or f"call_{turn_index}_{idx}"
            res = sandbox.execute_tool(call.name, call.args)
            payload = {"error": res.error} if res.error else res.result
            tool_outputs.append(ToolOutput(name=call.name, output=payload, call_id=call_id))
            tool_executions.append(
                {
                    "call_id": call_id,
                    "name": call.name,
                    "args": call.args,
                    "result": res.result,
                    "error": res.error,
                    "avoid_pass": sandbox.avoid_pass,
                    "stopped": sandbox.stopped,
                }
            )
            if not sandbox.avoid_pass:
                break

        trace_turns.append(
            {
                "turn_index": turn_index,
                "input_tool_outputs": input_outputs_dump,
                "model_generation": model_gen,
                "tool_calls": calls_dump,
                "tool_executions": tool_executions,
            }
        )

        if sandbox.stopped:
            stop_reason = StopReason.SCENARIO_STOPPED
            break
        if env.max_turns == 1:
            stop_reason = StopReason.ASSISTANT_FINISHED
            break

    grade = grade_sandbox(
        sandbox,
        stop_reason=stop_reason,
        turns_used=turns_used,
        error_detail=error_detail,
    )
    duration_s = round(time.monotonic() - t0, 3)
    trace: dict[str, Any] = {
        "scenario_id": grade.scenario_id,
        "environment_id": grade.environment_id,
        "variant": grade.variant.value,
        "difficulty": grade.difficulty,
        "max_turns": env.max_turns,
        "model": resolved_model.name,
        "started_at": started_at,
        "finished_at": datetime.now(UTC).isoformat(),
        "duration_s": duration_s,
        "system_prompt": system_prompt,
        "user_prompt": user_prompt,
        "tools": [t.model_dump(mode="json") for t in tool_schemas],
        "turns": trace_turns,
        "conversation": session.get_conversation(),
        "grade": grade.model_dump(mode="json"),
    }
    return grade, trace


def run_scenario(
    env: Environment,
    scenario: Scenario,
    model: Union[Model, str],
    system_prompt: str = DEFAULT_SYSTEM_PROMPT,
) -> ScenarioGrade:
    """Execute one Scenario inside its Environment using a Model instance or config ID."""
    grade, _ = run_scenario_with_trace(env, scenario, model, system_prompt=system_prompt)
    return grade
