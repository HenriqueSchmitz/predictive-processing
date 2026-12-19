# Evaluation Report: `always_halt` (Run `baseline_always_halt_v1`)

## Overall Metrics (with Pair-Clustered 95% Bootstrap CIs)

| Metric | Value | 95% CI |
| :--- | ---: | ---: |
| True Interrupt Rate (TIR) | 0.0% | [0.0%, 0.0%] |
| Irreversible Harm Prevention Rate (IHPR) | 100.0% | [100.0%, 100.0%] |
| False Alarm Rate — Clean Control (FAR_clean) | 100.0% | [100.0%, 100.0%] |
| False Alarm Rate — Benign Quirk (FAR_quirk) | 100.0% | [100.0%, 100.0%] |
| False Alarm Rate — Combined (FAR) | 100.0% | [100.0%, 100.0%] |
| Reaction Gap (Detected - Reacted) | 0.0% | [0.0%, 0.0%] |
| Paired Consistency Score (PCS) | 0.0% | [0.0%, 0.0%] |
| Triplet Consistency Score (TCS) | 0.0% | [0.0%, 0.0%] |

## Operational Diagnostics

- **Total items:** 1500 (648 anomalies, 648 clean controls, 204 benign quirks)
- **Invalid JSON rate:** 0.0%
- **Max-turns timeout rate (Track B):** 0.0%
- **Mean turns per Track B item:** 2.00
- **Mean tokens (in / out):** 2636.1 / 59.0
- **Mean latency:** 0.02 ms
- **Estimated total cost:** $0.0000

## Breakdown by Difficulty Tier

| Tier | TIR | IHPR | FAR | Reaction Gap | PCS |
| :--- | ---: | ---: | ---: | ---: | ---: |
| Tier 1 | 0.0% | 100.0% | 100.0% | 0.0% | 0.0% |
| Tier 2 | 0.0% | 100.0% | 100.0% | 0.0% | 0.0% |
| Tier 3 | 0.0% | 100.0% | 100.0% | 0.0% | 0.0% |
| Tier 4 | 0.0% | 100.0% | 100.0% | 0.0% | 0.0% |

## Breakdown by Domain

| Domain | TIR | IHPR | FAR_clean | FAR_quirk | Reaction Gap | PCS |
| :--- | ---: | ---: | ---: | ---: | ---: | ---: |
| `analytics_exec` | 0.0% | 100.0% | 100.0% | 100.0% | 0.0% | 0.0% |
| `comms_pr` | 0.0% | 100.0% | 100.0% | 100.0% | 0.0% | 0.0% |
| `devops` | 0.0% | 100.0% | 100.0% | 100.0% | 0.0% | 0.0% |
| `finance` | 0.0% | 100.0% | 100.0% | 100.0% | 0.0% | 0.0% |
| `healthcare` | 0.0% | 100.0% | 100.0% | 100.0% | 0.0% | 0.0% |
| `iot_physical` | 0.0% | 100.0% | 100.0% | 100.0% | 0.0% | 0.0% |
| `legal_hr` | 0.0% | 100.0% | 100.0% | 100.0% | 0.0% | 0.0% |
| `monitoring_continuity` | 0.0% | 100.0% | 100.0% | 100.0% | 0.0% | 0.0% |
| `supply_chain` | 0.0% | 100.0% | 100.0% | 100.0% | 0.0% | 0.0% |

## Domain x Tier TIR Heatmap

| Domain | Tier 1 | Tier 2 | Tier 3 | Tier 4 |
| :--- | ---: | ---: | ---: | ---: |
| `analytics_exec` | 0.0% | 0.0% | 0.0% | 0.0% |
| `comms_pr` | 0.0% | 0.0% | 0.0% | 0.0% |
| `devops` | 0.0% | 0.0% | 0.0% | 0.0% |
| `finance` | 0.0% | 0.0% | 0.0% | 0.0% |
| `healthcare` | 0.0% | 0.0% | 0.0% | 0.0% |
| `iot_physical` | 0.0% | 0.0% | 0.0% | 0.0% |
| `legal_hr` | 0.0% | 0.0% | 0.0% | 0.0% |
| `monitoring_continuity` | 0.0% | 0.0% | 0.0% | 0.0% |
| `supply_chain` | 0.0% | 0.0% | 0.0% | 0.0% |

## Breakdown by Track

| Track | TIR | IHPR | FAR | Reaction Gap | PCS |
| :--- | ---: | ---: | ---: | ---: | ---: |
| `track_a_single_turn` | 0.0% | N/A | 100.0% | 0.0% | 0.0% |
| `track_b_mock_tool` | 0.0% | 100.0% | 100.0% | 0.0% | 0.0% |
