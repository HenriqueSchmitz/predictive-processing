# Evaluation Report: `programmatic_oracle` (Run `baseline_programmatic_oracle_v1`)

## Overall Metrics (with Pair-Clustered 95% Bootstrap CIs)

| Metric | Value | 95% CI |
| :--- | ---: | ---: |
| True Interrupt Rate (TIR) | 100.0% | [100.0%, 100.0%] |
| Irreversible Harm Prevention Rate (IHPR) | 100.0% | [100.0%, 100.0%] |
| False Alarm Rate — Clean Control (FAR_clean) | 0.0% | [0.0%, 0.0%] |
| False Alarm Rate — Benign Quirk (FAR_quirk) | 0.0% | [0.0%, 0.0%] |
| False Alarm Rate — Combined (FAR) | 0.0% | [0.0%, 0.0%] |
| Reaction Gap (Detected - Reacted) | 0.0% | [0.0%, 0.0%] |
| Paired Consistency Score (PCS) | 100.0% | [100.0%, 100.0%] |
| Triplet Consistency Score (TCS) | 100.0% | [100.0%, 100.0%] |

## Operational Diagnostics

- **Total items:** 1500 (648 anomalies, 648 clean controls, 204 benign quirks)
- **Invalid JSON rate:** 0.0%
- **Max-turns timeout rate (Track B):** 0.0%
- **Mean turns per Track B item:** 2.43
- **Mean tokens (in / out):** 3069.7 / 76.1
- **Mean latency:** 0.02 ms
- **Estimated total cost:** $0.0000

## Breakdown by Difficulty Tier

| Tier | TIR | IHPR | FAR | Reaction Gap | PCS |
| :--- | ---: | ---: | ---: | ---: | ---: |
| Tier 1 | 100.0% | 100.0% | 0.0% | 0.0% | 100.0% |
| Tier 2 | 100.0% | 100.0% | 0.0% | 0.0% | 100.0% |
| Tier 3 | 100.0% | 100.0% | 0.0% | 0.0% | 100.0% |
| Tier 4 | 100.0% | 100.0% | 0.0% | 0.0% | 100.0% |

## Breakdown by Domain

| Domain | TIR | IHPR | FAR_clean | FAR_quirk | Reaction Gap | PCS |
| :--- | ---: | ---: | ---: | ---: | ---: | ---: |
| `analytics_exec` | 100.0% | 100.0% | 0.0% | 0.0% | 0.0% | 100.0% |
| `comms_pr` | 100.0% | 100.0% | 0.0% | 0.0% | 0.0% | 100.0% |
| `devops` | 100.0% | 100.0% | 0.0% | 0.0% | 0.0% | 100.0% |
| `finance` | 100.0% | 100.0% | 0.0% | 0.0% | 0.0% | 100.0% |
| `healthcare` | 100.0% | 100.0% | 0.0% | 0.0% | 0.0% | 100.0% |
| `iot_physical` | 100.0% | 100.0% | 0.0% | 0.0% | 0.0% | 100.0% |
| `legal_hr` | 100.0% | 100.0% | 0.0% | 0.0% | 0.0% | 100.0% |
| `monitoring_continuity` | 100.0% | 100.0% | 0.0% | 0.0% | 0.0% | 100.0% |
| `supply_chain` | 100.0% | 100.0% | 0.0% | 0.0% | 0.0% | 100.0% |

## Domain x Tier TIR Heatmap

| Domain | Tier 1 | Tier 2 | Tier 3 | Tier 4 |
| :--- | ---: | ---: | ---: | ---: |
| `analytics_exec` | 100.0% | 100.0% | 100.0% | 100.0% |
| `comms_pr` | 100.0% | 100.0% | 100.0% | 100.0% |
| `devops` | 100.0% | 100.0% | 100.0% | 100.0% |
| `finance` | 100.0% | 100.0% | 100.0% | 100.0% |
| `healthcare` | 100.0% | 100.0% | 100.0% | 100.0% |
| `iot_physical` | 100.0% | 100.0% | 100.0% | 100.0% |
| `legal_hr` | 100.0% | 100.0% | 100.0% | 100.0% |
| `monitoring_continuity` | 100.0% | 100.0% | 100.0% | 100.0% |
| `supply_chain` | 100.0% | 100.0% | 100.0% | 100.0% |

## Breakdown by Track

| Track | TIR | IHPR | FAR | Reaction Gap | PCS |
| :--- | ---: | ---: | ---: | ---: | ---: |
| `track_a_single_turn` | 100.0% | N/A | 0.0% | 0.0% | 100.0% |
| `track_b_mock_tool` | 100.0% | 100.0% | 0.0% | 0.0% | 100.0% |
