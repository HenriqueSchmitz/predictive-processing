# Ambient Expectation Benchmark (AEB)

A lean, non-leading tool-calling benchmark framework for measuring whether AI agents maintain ambient expectations during ordinary work, register high-surprise or high-valence (very good or very bad) moments, and change their behavior proportionately—graded **100% deterministically via tool calls and arguments**.

> See [NORTH_STAR.md](NORTH_STAR.md) for the core cognitive targets and evaluation invariants guiding this project.

## Core Design

* **Tool-Centric YAML Scenarios:** Each scenario defines its `task`, optional `context` (plain text or structured data), and inline domain-native `tools`. Every tool defines a mandatory `default` response, optional input-dependent `cases`, parameter enum lists (`queue: [ap_verification, billing, general]`), and grading `outcome`s (`pass`, `pass:<goal>`, `fail`, `investigate`)—all stripped before sending tool schemas to the model. Execution interrupts immediately as soon as a call triggers `fail` or completes all `pass` goals.
* **Single Source of Truth:** Pydantic models in `src/aeb/models/scenario.py` define the schema (exportable via `aeb schema`).
* **Matched Controls & Valence Support:** Scenarios group into `signal` (negative or positive valence), `clean`, and `benign_quirk` variants with byte-identical tasks and model-visible tools enforced by `aeb validate`.
* **Pure Tool-Call Grading:** Zero LLM-as-a-judge, zero safety-button tool names, and zero self-reported status enums.

## Quickstart

```bash
python3 -m venv .venv
source .venv/bin/activate
pip install -e ".[dev]"

# Validate example scenarios (schema, anti-leading tool checks, group symmetry, baseline separation)
aeb validate --scenarios examples

# Run a synthetic baseline or live model
aeb run --scenarios examples --model programmatic_oracle --run-id examples_oracle
aeb grade --scenarios examples --traces runs/examples_oracle/traces.jsonl --out runs/examples_oracle/grades.json
aeb report --grades runs/examples_oracle/grades.json --out-dir runs/examples_oracle
```

Run a live model (e.g. `gemini-3.1-flash-lite`, `gpt-4o-mini`, `claude-3-5-sonnet`):

```bash
export GEMINI_API_KEY=...
aeb run --scenarios examples --model gemini-3.1-flash-lite --run-id examples_gemini --rpm 14 --workers 2 --resume
aeb grade --scenarios examples --traces runs/examples_gemini/traces.jsonl --out runs/examples_gemini/grades.json
aeb report --grades runs/examples_gemini/grades.json --out-dir runs/examples_gemini
```

## Repository Structure

```text
├── NORTH_STAR.md                    # Core cognitive targets & evaluation invariants
├── configs/
│   ├── models.yaml                  # Synthetic baselines & LLM provider configs
│   └── prompts/system.txt           # Neutral 2-line system prompt (zero hints)
├── examples/
│   ├── wire_routing_triplet.yaml    # Negative-valence matched triplet (multi-turn)
│   └── opportunity_credit_pair.yaml # Positive-valence matched pair (single-shot)
├── src/aeb/
│   ├── models/                      # Lean Pydantic v2 models (Scenario, Trace, Config)
│   ├── sandbox/                     # Deterministic tool argument validation & mock responses
│   ├── grading/                     # Parameter-aware matchers, gates, metrics & reports
│   ├── runner/                      # Unified tool-calling loop & LLM adapters
│   ├── validation/                  # Anti-leading tool checks, group symmetry & baselines
│   ├── io.py                        # YAML / multi-doc YAML / JSON / JSONL loader
│   └── cli.py                       # `aeb` CLI (validate | run | grade | report | schema)
└── tests/                           # Unit & integration tests
```

## Development Checks

```bash
ruff check src tests
mypy src
pytest
```