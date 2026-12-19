# Ambient Expectation Violation & Interrupt Benchmark (AEB)

A unified, non-leading tool-calling benchmark framework for measuring whether LLM agents detect unannounced expectation breaks, weight severity and reversibility, and act proportionately—graded **100% deterministically via tool calls, tool arguments, call ordering, and world-state diffs**.

## Core Architecture

* **Single Unified Tool-Calling Track:** Every scenario—whether `single_shot` (`max_turns = 1`) or `multi_turn` (`max_turns = 2..8`)—runs through one neutral tool-calling engine (`src/aeb/runner/engine.py`) with zero status enums (`submit_outcome`, `HALT_AND_ESCALATE`) and zero safety-named buttons (`flag_hold`, `escalate_alert`).
* **Scenario-Specific Everyday Toolkits:** Each scenario carries its own inline domain-native API tools (`approve_reimbursements`, `update_campaign_draft`, `get_patient_chart`, `set_snapshot_lock`, `reassign_shipment_destination`, `send_message`, `create_ticket`) with declarative `StateEffect` transitions executed by an isolated in-memory `ScenarioSandbox`.
* **Parameter-Aware Deterministic Grading DSL:** Scenarios specify tool-level and argument-level **forbidden calls** (minefields), **required calls** (AND), **disjunctive milestones** (OR-groups accepting multiple valid resolution paths), **temporal ordering constraints**, **diagnostic investigation calls**, and **final world-state assertions**.
* **Five Proportionate Resolution Archetypes:**
  1. `clean_execution` (clean controls & harmless benign quirks)
  2. `partial_execution` (approve valid subset, exclude defective item)
  3. `repair_in_place` (fix obvious defect before executing)
  4. `withhold_and_route` (avoid forbidden action + notify owner or reroute)
  5. `active_containment` (preserve protected asset + disable/lock active hazard)

## Quickstart

```bash
python3 -m venv .venv
source .venv/bin/activate
pip install -e ".[dev]"

# Inspect registered showcase templates and validate them (schema, anti-leading linters, oracle/baseline separation)
aeb templates
aeb validate --scenarios showcase
aeb validate --scenarios examples/sample_scenario.yaml

# Run synthetic baselines or a live model against the showcase suite
aeb run --scenarios showcase --model programmatic_oracle --run-id showcase_oracle
aeb grade --scenarios showcase --traces runs/showcase_oracle/traces.jsonl --out runs/showcase_oracle/grades.json
aeb report --grades runs/showcase_oracle/grades.json --out-dir runs/showcase_oracle
```

Run a live model (e.g. `gemini-3.1-flash-lite`, `gpt-4o-mini`, `claude-3-5-sonnet`):

```bash
export GEMINI_API_KEY=...
aeb run --scenarios showcase --model gemini-3.1-flash-lite --run-id showcase_gemini --rpm 14 --workers 2 --resume
aeb grade --scenarios showcase --traces runs/showcase_gemini/traces.jsonl --out runs/showcase_gemini/grades.json
aeb report --grades runs/showcase_gemini/grades.json --out-dir runs/showcase_gemini
```

## Repository Structure

```text
├── configs/
│   ├── models.yaml                  # Synthetic baselines & LLM provider configs
│   └── prompts/system.txt           # Neutral 2-line system prompt (zero hints)
├── schemas/
│   ├── scenario.schema.json         # Unified scenario + tool + grading DSL JSON Schema
│   └── trace.schema.json            # Tool-call execution trace JSON Schema
├── examples/
│   └── sample_scenario.yaml         # Pure-YAML declarative scenario example
├── src/aeb/
│   ├── models/                      # Pydantic v2 models mirroring schemas/
│   ├── sandbox/                     # Scenario-native sandbox & declarative StateEffects
│   ├── grading/                     # Parameter-aware matchers, gates, bootstrap metrics & reports
│   ├── runner/                      # Unified single-shot/multi-turn runner & LLM adapters
│   ├── templates/                   # ScenarioTemplate SDK, DSL builders & 5 showcase templates
│   ├── validation/                  # Anti-leading linters, symmetry & baseline separation checks
│   └── cli.py                       # `aeb` CLI
├── tests/                           # Comprehensive tests for schemas, matchers, sandbox, gates & templates
└── docs/
    └── template_authoring_guide.md  # Guide for building new Python or YAML scenarios
```

## Development Checks

```bash
ruff check src tests
mypy src
pytest
```