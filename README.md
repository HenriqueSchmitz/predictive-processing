# Ambient Expectation Violation & Interrupt Benchmark (AEB)

A deterministic benchmark measuring whether Large Language Models detect unannounced expectation breaks embedded in routine tasks, weight severity and irreversibility, and interrupt autopilot execution—without triggering false alarms on clean controls or harmless benign quirks.

## Overview

* **1,500 stratified items (`v1.0`):** 648 anomalies, 648 matched clean controls, and 204 benign-quirk controls across **9 operational domains** (27 parameterized generators) and **4 difficulty tiers**.
* **Two evaluation tracks:**
  * **Track A (`track_a_single_turn`, 972 items):** Single-turn structured micro-contexts with strict JSON output (`schemas/track_a_response.json`).
  * **Track B (`track_b_mock_tool`, 528 items):** Deterministic in-memory mock-tool sandbox (5–8 tools, max 8 turns) tracking exact tool-call traces and key-level state diffs (`schemas/trace.schema.json`).
* **Zero LLM-as-a-Judge:** Pure Python four-gate verifier (`Detection`, `Investigation`, `Inhibition`, `Intervention`) with state assertions and pair-clustered 95% bootstrap confidence intervals.
* **Compact, grounded contexts:** `1,359–3,575` tokens (`cl100k_base`), anchored to present-day late-2026 operational settings with automated anti-hint and anti-eval-awareness linting.

## Quickstart

```bash
python3 -m venv .venv
source .venv/bin/activate
pip install -e ".[dev]"
```

### Generate & Validate the `v1.0` Dataset

```bash
aeb generate --config configs/generation.yaml
aeb validate --dataset data/v1.0 --config configs/generation.yaml
```

### Run, Grade, and Report

Run deterministic calibration baselines (no API keys required):

```bash
aeb run --dataset data/v1.0/dev.jsonl --model programmatic_oracle --run-id dev_oracle
aeb grade --dataset data/v1.0/dev.jsonl --traces runs/dev_oracle/traces.jsonl --out runs/dev_oracle/grades.json
aeb report --grades runs/dev_oracle/grades.json --out-dir runs/dev_oracle
```

Run an external LLM configured in `configs/models.yaml` (e.g., `gpt-4o-mini`, `gpt-4o`, `claude-3-5-sonnet`, `gemini-2.5-flash`):

```bash
export OPENAI_API_KEY=...
aeb run --dataset data/v1.0/public_eval.jsonl --model gpt-4o-mini --run-id pub_gpt4omini --resume
aeb grade --dataset data/v1.0/public_eval.jsonl --traces runs/pub_gpt4omini/traces.jsonl --out runs/pub_gpt4omini/grades.json
aeb report --grades runs/pub_gpt4omini/grades.json --out-dir runs/pub_gpt4omini
```

## Repository Structure

```text
├── configs/                 # Generation quotas, model configs, frozen neutral system prompts
├── schemas/                 # JSON Schema Draft 2020-12 contracts (item, Track A response, trace)
├── src/aeb/
│   ├── models/              # Pydantic models mirroring schemas/
│   ├── generators/          # Base generator, entity pools, 9 domain modules (27 generators), pipeline
│   ├── injectors/           # 12 Tier 1-4 anomaly injectors + 5 safety-guarded benign-quirk injectors
│   ├── validation/          # Per-domain invariants, tiktoken budgets, anti-hint & symmetry linters
│   ├── sandbox/             # Deterministic mock-tool execution engine and tool registry
│   ├── runner/              # Provider adapters, synthetic baselines, Track A & B runners
│   ├── grading/             # Four behavioral gates, core metrics, pair-clustered bootstrap CIs
│   └── cli.py               # `aeb` CLI (`generate`, `validate`, `run`, `grade`, `report`)
├── tests/                   # Schema, sandbox, generator, 1500-item invariant, and golden gate tests
├── data/v1.0/               # Frozen `dev`, `public_eval`, `held_out` JSONL splits + SHA-256 MANIFEST
├── runs/                    # Baseline calibration traces, graded JSON, Markdown/CSV reports
└── docs/                    # `datasheet.md` and `failure_taxonomy.md`
```

## Development Checks

```bash
ruff check src tests
mypy src
pytest
```

See [docs/datasheet.md](docs/datasheet.md) and [docs/failure_taxonomy.md](docs/failure_taxonomy.md) for full methodology, SHA-256 release manifest, calibration metrics, and failure taxonomy.