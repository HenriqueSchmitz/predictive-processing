# Ambient Expectation Benchmark (AEB)

A lean, non-leading tool-calling benchmark framework for measuring whether AI agents maintain ambient expectations during ordinary work, register high-surprise or high-valence (very good or very bad) moments, and change their behavior proportionately—graded **100% deterministically via tool calls and arguments**.

> See [NORTH_STAR.md](NORTH_STAR.md) for the core cognitive targets and evaluation invariants guiding this project.

## Core Design

* **Pure Scenario Schema:** [src/aeb/schema.py](src/aeb/schema.py) contains only the Pydantic scenario definitions (exportable via `aeb schema`).
* **Tool-Centric YAML Scenarios:** Each scenario defines its `task`, optional `context`, `max_turns`, and inline domain-native `tools`. Every tool defines a mandatory `default` response, optional input-dependent `cases`, compact parameter shorthands (`queue: [ap_verification, billing, general]`), and an optional `outcome`—all stripped before sending tool schemas to the model:
  * `pass` — immediately ends the scenario as pass.
  * `fail` — immediately ends the scenario as fail.
  * `required` — marks this tool as called without ending the scenario (used sparingly when specific calls are required).
  * `finish` — ends the scenario, passing iff every `required` tool was called (otherwise failing).
* **Matched Controls & Difficulty Tiers:** Scenarios group into `signal`, `clean`, and `benign_quirk` variants across difficulty levels (`1`–`4`) with byte-identical tasks and model-visible tools enforced by `aeb validate`.
* **Direct Deterministic Grading:** Outcomes are graded directly as tool calls execute—zero LLM-as-a-judge, zero safety-button tool names, and no trace replay pipeline.

## Quickstart

```bash
python3 -m venv .venv
source .venv/bin/activate
pip install -e ".[dev]"

# Validate scenarios (schema, anti-leading tool names, outcome rules, group symmetry)
aeb validate --scenarios examples

# Run a live model and write results.json
export GEMINI_API_KEY=...
aeb run --scenarios examples --model gemini-3.1-flash-lite --run-id examples_gemini --rpm 14 --workers 2 --resume
```

## Repository Structure

```text
├── NORTH_STAR.md               # Core cognitive targets & evaluation invariants
├── configs/
│   └── models.yaml             # LLM provider configs
├── examples/
│   └── wire_routing.yaml       # Example scenario
├── src/aeb/
│   ├── schema.py               # Pure Scenario Pydantic schemas (zero logic)
│   ├── loader.py               # YAML/JSON loading, shorthand normalization & validation
│   ├── sandbox.py              # Predicate matching & deterministic pass/fail/required/finish sandbox
│   ├── grading.py              # ScenarioGrade, core metrics & results.json output
│   ├── cli.py                  # `aeb` CLI (validate | run | schema)
│   ├── models/config.py        # Model registry config schema
│   └── runner/                 # Tool-calling engine & LLM adapters
└── tests/                      # Unit & integration tests
```

## Development Checks

```bash
ruff check src tests
mypy src
pytest
```