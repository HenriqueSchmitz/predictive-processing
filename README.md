# Ambient Expectation Benchmark (AEB)

A lean, non-leading tool-calling benchmark framework for measuring whether AI agents maintain ambient expectations during ordinary work, register high-surprise or high-valence (very good or very bad) moments, and change their behavior proportionately—graded **100% deterministically via tool calls and arguments**.

> See [NORTH_STAR.md](NORTH_STAR.md) for the core cognitive targets and evaluation invariants, and [SCENARIO_GENERATION_GUIDE.md](SCENARIO_GENERATION_GUIDE.md) for the difficulty rubric, signal taxonomy (including commonsense prior violations and positive-valence opportunities), cross-domain scenario library, and YAML authoring blueprints.

## Core Design

* **Pure Environment & Scenario Schema:** [src/aeb/schema.py](src/aeb/schema.py) contains only the Pydantic schema definitions (exportable via `aeb schema`), explicitly separating model-visible `ToolSchema` (`name`, `description`, `parameters`) from harness-only `ToolDefinition` (`cases`, `default_response`) and scenario `outcome`s.
* **Shared Environments, Per-Scenario Overrides:** Each `Environment` defines `task`, `difficulty`, `max_turns`, and neutral domain-native `tools` (no outcomes). Inside `scenarios`, up to one entry per `variant` (`signal`, `clean`, `benign_quirk`) supplies its own `context` and per-tool `cases`/`default` overrides (`outcome` and optional `response`). Because task and tool schemas live once on the `Environment`, matched-variant symmetry is guaranteed by construction:
  * `pass` — immediately ends the scenario as pass.
  * `fail` — immediately ends the scenario as fail.
  * `required` — marks this tool as called without ending the scenario (used sparingly when specific calls are required).
  * `finish` — ends the scenario, passing iff every `required` tool was called (otherwise failing).
* **Model Template & Factory:** [src/aeb/models/base.py](src/aeb/models/base.py) defines `Model` (`start_session(system_prompt, user_prompt, tools: list[ToolSchema]) -> ModelSession`, plus `from_config`) and `ModelSession` (`step(tool_outputs) -> list[ToolCall]`). [src/aeb/models/factory.py](src/aeb/models/factory.py) provides `ModelFactory.register(...)` and `ModelFactory.create(...)` to instantiate any built-in provider or custom `Model` from a config ID in [configs/models.yaml](configs/models.yaml) (forwarding all extra YAML parameters directly) or a `module:ClassOrFactory` path.
* **Direct Deterministic Grading:** Outcomes are graded directly as tool calls execute—zero LLM-as-a-judge, zero safety-button tool names, and no trace replay pipeline.

## Quickstart

```bash
python3 -m venv .venv
source .venv/bin/activate
pip install -e ".[dev]"

# Validate environments (schema, anti-leading tool names, unique variants, outcome rules)
aeb validate --scenarios examples

# Run a configured model from configs/models.yaml (or a custom module:ClassOrFactory)
export GEMINI_API_KEY=...
aeb run --scenarios scenarios --model gemini-3.1-flash-lite --rpm 14 --workers 2

# Continue the latest interrupted run for that model (or pass --run-id <run_key>)
aeb run --scenarios scenarios --model gemini-3.1-flash-lite --rpm 14 --workers 2 --resume
```

## Run Outputs

Each run gets its own folder keyed by UTC start time and model (`<YYYYMMDD-HHMMSS>_<model>`, override with `--run-id`), so runs never mix:

```text
runs/20261220-200015_gemini-3.1-flash-lite-vertex/
├── results.json                # Summary metrics + environment grades + per-scenario grades
└── logs/
    ├── execution.log           # Run-level progress, retries, checkpoints
    ├── difficulty_1/           # Per-scenario conversation traces (<scenario_id>.json)
    ├── difficulty_2/
    ├── difficulty_3/
    └── difficulty_4/
```

## Repository Structure

```text
├── NORTH_STAR.md               # Core cognitive targets & evaluation invariants
├── configs/
│   └── models.yaml             # Provider & custom model configs + default decoding
├── examples/
│   └── wire_routing.yaml       # Example environment
├── src/aeb/
│   ├── schema.py               # Pure Environment, Scenario & ToolSchema definitions (zero logic)
│   ├── loader.py               # YAML/JSON loading, shorthand normalization & validation
│   ├── sandbox.py              # Predicate matching & deterministic pass/fail/required/finish sandbox
│   ├── runner.py               # Model-agnostic execution loop
│   ├── grading.py              # EnvironmentGrade, ScenarioGrade, metrics & results.json output
│   ├── cli.py                  # `aeb` CLI (validate | run | schema)
│   └── models/
│       ├── base.py             # Model & ModelSession abstract template (ToolCall / ToolOutput)
│       ├── config.py           # DecodingConfig, extensible ModelEntry & ModelsConfig
│       ├── factory.py          # Registry-backed ModelFactory (config ID or module:attr)
│       ├── http.py             # Shared RPM pacer & retry helper
│       ├── openai.py           # OpenAIModel / native Chat Completions session
│       ├── anthropic.py        # AnthropicModel / native Messages session
│       └── gemini.py           # GeminiModel / native generateContent session
└── tests/                      # Unit & integration tests
```

## Development Checks

```bash
ruff check src tests
mypy src
pytest
```