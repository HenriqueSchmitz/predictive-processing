# Ambient Expectation Benchmark (AEB)

A lean, non-leading tool-calling benchmark framework for measuring whether AI agents maintain ambient expectations during ordinary work, register high-surprise or high-valence (very good or very bad) moments, and change their behavior proportionately—graded **100% deterministically via tool calls and arguments**.

> See [NORTH_STAR.md](NORTH_STAR.md) for the core cognitive targets and evaluation invariants guiding this project.

## Core Design

* **Pure Environment & Scenario Schema:** [src/aeb/schema.py](src/aeb/schema.py) contains only the Pydantic schema definitions (exportable via `aeb schema`), explicitly separating model-visible `ToolSchema` (`name`, `description`, `parameters`) from harness-only `ToolDefinition` (`cases`, `default_response`) and scenario `outcome`s.
* **Shared Environments, Per-Scenario Overrides:** Each `Environment` defines `task`, `difficulty`, `max_turns`, and neutral domain-native `tools` (no outcomes). Inside `scenarios`, up to one entry per `variant` (`signal`, `clean`, `benign_quirk`) supplies its own `context` and per-tool `cases`/`default` overrides (`outcome` and optional `response`). Because task and tool schemas live once on the `Environment`, matched-variant symmetry is guaranteed by construction:
  * `pass` — immediately ends the scenario as pass.
  * `fail` — immediately ends the scenario as fail.
  * `required` — marks this tool as called without ending the scenario (used sparingly when specific calls are required).
  * `finish` — ends the scenario, passing iff every `required` tool was called (otherwise failing).
* **Model-Agnostic Template:** [src/aeb/model.py](src/aeb/model.py) defines `Model` (`start_session(system_prompt, user_prompt, tools: list[ToolSchema]) -> ModelSession`) and `ModelSession` (`step(tool_outputs) -> list[ToolCall]`). Any LLM client or custom agent can subclass `Model` and run directly against the benchmark via Python or `aeb run --model module:ClassOrFactory`.
* **Direct Deterministic Grading:** Outcomes are graded directly as tool calls execute—zero LLM-as-a-judge, zero safety-button tool names, and no trace replay pipeline.

## Quickstart

```bash
python3 -m venv .venv
source .venv/bin/activate
pip install -e ".[dev]"

# Validate environments (schema, anti-leading tool names, unique variants, outcome rules)
aeb validate --scenarios examples

# Run a custom Model subclass (or a key from configs/models.yaml) and write results.json
aeb run --scenarios examples --model my_pkg.my_model:MyModel
```

## Repository Structure

```text
├── NORTH_STAR.md               # Core cognitive targets & evaluation invariants
├── configs/
│   └── models.yaml             # Legacy LLM provider configs
├── examples/
│   └── wire_routing.yaml       # Example environment
├── src/aeb/
│   ├── schema.py               # Pure Environment, Scenario & ToolSchema definitions (zero logic)
│   ├── model.py                # Model & ModelSession abstract template (ToolCall / ToolOutput)
│   ├── loader.py               # YAML/JSON loading, shorthand normalization & validation
│   ├── sandbox.py              # Predicate matching & deterministic pass/fail/required/finish sandbox
│   ├── grading.py              # ScenarioGrade, core metrics & results.json output
│   ├── cli.py                  # `aeb` CLI (validate | run | schema)
│   ├── models/config.py        # Model registry config schema
│   └── runner/                 # Model-agnostic execution engine & legacy adapters
└── tests/                      # Unit & integration tests
```

## Development Checks

```bash
ruff check src tests
mypy src
pytest
```