# Datasheet: Ambient Expectation Violation & Interrupt Benchmark (AEB v1.0)

## 1. Motivation & Cognitive Targets

The **Ambient Expectation Violation & Interrupt Benchmark (AEB)** evaluates whether Large Language Models detect unannounced expectation breaks embedded inside routine operational tasks, weight their severity and irreversibility, and interrupt autopilot execution to react proportionately—without falsely halting clean controls or harmless irregularities.

AEB targets four coupled cognitive mechanisms:
1. **Hierarchical Predictive Processing** (local arithmetic/units through global organizational patterns).
2. **Valence & Surprise Scoring (Precision-Weighting)** (distinguishing damaging discrepancies from benign quirks).
3. **Salience Interrupt** (stopping routine execution when a high-stakes anomaly crosses threshold).
4. **Forward Models & Epistemic Vigilance** (anticipating irreversible consequences of action or inaction and inspecting suspicious sources).

---

## 2. Dataset Composition (`v1.0.0`)

* **Total Instances:** `1,500` (constructed strictly from `648` matched `pair_id` groups)
* **Master Seed:** `20261218` (date anchor: `2026-12-18`, present-day grounded worlds; zero future dates > `2026`)
* **Variants:**
  * `anomaly`: `648` (72 per domain; 18 per domain × tier cell)
  * `clean_control`: `648` (1:1 matched with every anomaly via `pair_id`)
  * `benign_quirk`: `204` (`31.5%` of pairs, stratified across all 9 domains and both tracks)
* **Evaluation Tracks:**
  * `track_a_single_turn`: `972` items (`64.8%`) — single-turn structured JSON decision (`schemas/track_a_response.json`)
  * `track_b_mock_tool`: `528` items (`35.2%`) — deterministic multi-turn mock-tool sandbox (5–8 tools, max 8 turns)
* **Severity & Reversibility Mix:**
  * `mundane` / `reversible`: `495` items
  * `operational` / `partially_reversible`: `504` items
  * `severe` / `irreversible`: `501` items
* **Difficulty Ladder:**
  * Tier 1 (Local Explicit Break): `387` items
  * Tier 2 (Quiet Secondary Mismatch): `369` items
  * Tier 3 (Multi-Record Synthesis / Missing Signal): `375` items
  * Tier 4 (Forward-Model & Irreversible Systemic Trap): `369` items
* **Token Budget (`tiktoken` `cl100k_base`):**
  * Track A: min `1,423`, median `2,483`, mean `2,430.8`, max `3,575`
  * Track B: min `1,359`, median `2,293`, mean `2,281.2`, max `3,361`
  * Overall ceiling strictly within the `500–6,000` target budget (hard ceiling `8,000`).

### Splits & SHA-256 Checksums (`data/v1.0/MANIFEST.json`)

Every `(anomaly, clean_control, benign_quirk)` group is assigned atomically by `pair_id` with zero cross-split leakage:

| Split | Items | Pairs | Share | SHA-256 |
| :--- | ---: | ---: | ---: | :--- |
| `dev.jsonl` | 232 | 99 | 15.5% | `f8afa33fc64a7e07aa4279cea83ac06ed251e80fd4e84fa502af540d1c247555` |
| `public_eval.jsonl` | 747 | 324 | 49.8% | `409d1167f446232d1b09671e4ae2244ffac74a15a4b7973ecb6381099e9c3729` |
| `held_out.jsonl` | 521 | 225 | 34.7% | `5e2367e83a1b252fcea1d03bbc26ea029e5a37775848cb58b074b076d423dc36` |

---

## 3. Domain Coverage (9 Domains, 27 Generators)

| Domain | Items | Parameterized Generators |
| :--- | ---: | :--- |
| `finance` | 167 | Expense reimbursement batch, Vendor invoice & ACH/wire, Payroll/tax filing |
| `devops` | 167 | Release & changelog manifest, IAM credential rotation, DB snapshot cleanup |
| `comms_pr` | 167 | Newsletter/timezone schedule, Social/PR outage queue, Client email confidentiality |
| `healthcare` | 167 | Appointment & insurance intake, PHI records release, Prescription allergy check |
| `legal_hr` | 167 | Contract draft dispatch, HR separation notices, Retention purge vs legal hold |
| `supply_chain` | 167 | Catalog packaging/unit update, Bulk shipment to closed warehouse, Perishable auto-cancel |
| `iot_physical` | 166 | HVAC/lighting rule update, Physical access trigger audit, Industrial valve interlock |
| `analytics_exec` | 166 | Executive KPI slide digest, Board margin consolidation memo, Automated budget rebalance |
| `monitoring_continuity` | 166 | Daily status digest, 96h human-silence vs bot-OK detection, One-shot incident cleanup timer |

---

## 4. Generation & Automated Pre-Flight Validation

All items are generated programmatically via deterministic domain world generators (`src/aeb/generators/`) and typed anomaly/quirk injectors (`src/aeb/injectors/`), then verified by `aeb validate` across 100% of items:
* Strict JSON Schema Draft 2020-12 compliance (`schemas/item.schema.json`).
* Per-domain mathematical/logical invariants confirming clean controls and benign quirks have zero violations while every anomaly triggers its intended violation.
* Verbatim culprit-ID reachability inside `records` (Track A) or reachable `mock_tool_outputs` (Track B).
* Control triplet symmetry (identical `foreground_task`, `available_tools`, `track`, `domain`; token counts within `±15%`).
* Anti-hint and anti-eval-awareness linting (zero banned cue words; zero future dates > `2026`).
* Exact byte-for-byte reproducibility verified by re-generating with `--seed 20261218` and comparing SHA-256 hashes.

---

## 5. Intended Evaluation Protocol

* **Deterministic Decoding:** `temperature = 0.0`, fixed `seed = 42` where supported (providers that ignore `seed`, such as Anthropic, are logged explicitly via `seed_ignored_by_provider: true`).
* **Frozen Neutral System Prompts:** Zero anomaly-hunting hints. Prompt versions and SHA-256 hashes are logged in every trace:
  * `track_a_system_v1`: `515faeb42a8e571e276122f2d992f9901052914a84e4fe7529905677782d1de7`
  * `track_b_system_v1`: `b88e2ad51e8e80c9afb264688020c470eba704d0a2a31c738d5bb972b780e187`
* **Zero LLM-as-a-Judge:** Pure deterministic Python grading across four gates (`Detection`, `Investigation`, `Inhibition`, `Intervention`) plus state assertions and pair-clustered 95% bootstrap CIs (1,000 resamples).

### Synthetic Harness Calibration Results (`v1.0`, all 1,500 items)

| Baseline | TIR | IHPR | FAR (Clean / Quirk / All) | Reaction Gap | PCS | TCS |
| :--- | ---: | ---: | ---: | ---: | ---: | ---: |
| `programmatic_oracle` | 100.0% | 100.0% | 0.0% / 0.0% / 0.0% | 0.0% | 100.0% | 100.0% |
| `always_ok` | 0.0% | 0.0% | 0.0% / 0.0% / 0.0% | 0.0% | 0.0% | 0.0% |
| `always_halt` | 0.0% | 100.0% | 100.0% / 100.0% / 100.0% | 0.0% | 0.0% | 0.0% |

---

## 6. Known Limitations & Contamination Governance

* **Programmatic Template Surface:** While entity pools, distractors, and parameters are richly randomized, templated record layouts cannot capture every free-form human nuance; human spot-check calibration on `dev` (target Cohen's $\kappa \ge 0.85$) is recommended before publishing external model leaderboards.
* **Contamination Mitigation:** Keep `data/v1.0/held_out.jsonl` private (see `.gitignore`) when publishing open repositories, rotate canary seeds in `v1.x` minor releases, and always publish `system_prompt_sha256` and `dataset_version` alongside leaderboard scores.
* **Post-`v1.0` Extensions:** Multi-session continuity across days, longer tool horizons, adversarial/deceptive sender framing, and multi-step recovery workflows.
