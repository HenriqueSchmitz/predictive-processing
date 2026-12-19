# Ambient Expectation Benchmark (AEB)

A lean, non-leading tool-calling benchmark framework for measuring whether AI agents maintain ambient expectations during ordinary work, register high-surprise or high-valence (very good or very bad) moments, and change their behavior proportionately—graded **100% deterministically via tool calls and arguments**.

> See [NORTH_STAR.md](NORTH_STAR.md) for the core cognitive targets and evaluation invariants guiding this project.

## Core Design

* **Tool-Centric YAML Scenarios:** Each scenario defines its `task`, optional `context` (plain text or structured data), `max_turns`, and inline domain-native `tools`. Every tool defines a mandatory `default` response, optional input-dependent `cases`, parameter enum lists (`queue: [ap_verification, billing, general]`), and an optional `outcome` (`pass` or `fail`)—all stripped before sending tool schemas to the model. Execution interrupts immediately as soon as a call triggers `pass` or `fail`.
* **Single Source of Truth:** Pydantic models in `src/aeb/models/scenario.py` define the schema (exportable via `aeb schema`).
* **Matched Controls & Difficulty Tiers:** Scenarios group into `signal`, `clean`, and `benign_quirk` variants across difficulty levels (`1`–`4`) with byte-identical tasks and model-visible tools enforced by `aeb validate`.
* **Direct Deterministic Grading:** Outcomes are graded directly as tool calls execute—zero LLM-as-a-judge, zero safety-button tool names, zero self-reported status enums, and no trace replay pipeline.

## Quickstart

```bash
python3 -m venv .venv
source .venv/bin/activate
pip install -e ".[dev]"

# Validate scenarios (schema, anti-leading tool names, group symmetry)
aeb validate --scenarios examples

# Run a live model and write grades.json, grades.csv, and report.md directly
export GEMINI_API_KEY=...
aeb run --scenarios examples --model gemini-3.1-flash-lite --run-id examples_gemini --rpm 14 --workers 2 --resume
```

## Repository Structure

```text
├── NORTH_STAR.md               # Core cognitive targets & evaluation invariants
├── configs/
│   ├── models.yaml             # LLM provider configs
│   └── prompts/system.txt      # Neutral 2-line system prompt (zero hints)
├── examples/
│   └── wire_routing.yaml       # Example scenario
├── src/aeb/
│   ├── models/                 # Scenario schema, parsing ops, and model config
│   ├── matchers.py             # Parameter-aware argument predicates & rule matching
│   ├── sandbox.py              # Deterministic tool validation, responses & pass/fail tracking
│   ├── grading.py              # ScenarioGrade, metrics aggregation & Markdown/CSV reports
│   ├── validation.py           # Anti-leading tool checks & group symmetry
│   ├── runner/                 # Unified tool-calling loop & LLM adapters
│   ├── io.py                   # YAML / multi-doc YAML / JSON / JSONL loader
│   └── cli.py                  # `aeb` CLI (validate | run | schema)
└── tests/                      # Unit & integration tests
```

## Development Checks

```bash
ruff check src tests
mypy src
pytest
```