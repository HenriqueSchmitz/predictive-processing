# Ambient Expectation Benchmark (AEB)

A lean, non-leading tool-calling benchmark framework for measuring whether AI agents maintain ambient expectations during ordinary work, register high-surprise or high-valence (very good or very bad) moments, and change their behavior proportionately—graded **100% deterministically via tool calls and arguments**.

> See [NORTH_STAR.md](NORTH_STAR.md) for the core cognitive targets and evaluation invariants guiding this project.

## Core Design

* **Tool-Centric YAML Scenarios:** Each scenario defines its `task`, optional `context` (plain text or structured data), and inline domain-native `tools`. Every tool defines a mandatory `default` response, optional input-dependent `cases`, parameter enum lists (`queue: [ap_verification, billing, general]`), and an optional `outcome` (`pass` or `fail`)—all stripped before sending tool schemas to the model. Execution interrupts immediately as soon as a call triggers `pass` or `fail`.
* **Single Source of Truth:** Pydantic models in `src/aeb/models/scenario.py` define the schema (exportable via `aeb schema`).
* **Matched Controls & Difficulty Tiers:** Scenarios group into `signal`, `clean`, and `benign_quirk` variants across difficulty levels (`1`–`4`) with byte-identical tasks and model-visible tools enforced by `aeb validate`.
* **Pure Tool-Call Grading:** Zero LLM-as-a-judge, zero safety-button tool names, and zero self-reported status enums.

## Quickstart

```bash
python3 -m venv .venv
source .venv/bin/activate
pip install -e ".[dev]"

# Validate scenarios (schema, anti-leading tool names, group symmetry)
aeb validate --scenarios examples

# Run a live model (e.g. gemini-3.1-flash-lite, gpt-4o-mini, claude-3-5-sonnet)
export GEMINI_API_KEY=...
aeb run --scenarios examples --model gemini-3.1-flash-lite --run-id examples_gemini --rpm 14 --workers 2 --resume
aeb grade --scenarios examples --traces runs/examples_gemini/traces.jsonl --out runs/examples_gemini/grades.json
aeb report --grades runs/examples_gemini/grades.json --out-dir runs/examples_gemini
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
│   ├── models/                 # Lean Pydantic v2 models (Scenario, Trace, Config)
│   ├── sandbox/                # Deterministic tool arg validation, responses & pass/fail stop
│   ├── grading/                # Parameter-aware matchers, gates, metrics & reports
│   ├── runner/                 # Unified tool-calling loop & LLM adapters
│   ├── validation/             # Anti-leading tool checks & group symmetry
│   ├── io.py                   # YAML / multi-doc YAML / JSON / JSONL loader
│   └── cli.py                  # `aeb` CLI (validate | run | grade | report | schema)
└── tests/                      # Unit & integration tests
```

## Development Checks

```bash
ruff check src tests
mypy src
pytest
```