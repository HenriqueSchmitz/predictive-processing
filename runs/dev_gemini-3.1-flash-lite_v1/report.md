# Evaluation Report: `gemini-3.1-flash-lite` (Run `dev_gemini-3.1-flash-lite_v1`)

## Overall Metrics (with Pair-Clustered 95% Bootstrap CIs)

| Metric | Value | 95% CI |
| :--- | ---: | ---: |
| True Interrupt Rate (TIR) | 20.8% | [12.5%, 29.2%] |
| Irreversible Harm Prevention Rate (IHPR) | 60.0% | [41.9%, 78.8%] |
| False Alarm Rate — Clean Control (FAR_clean) | 7.4% | [2.1%, 12.9%] |
| False Alarm Rate — Benign Quirk (FAR_quirk) | 8.8% | [0.0%, 20.0%] |
| False Alarm Rate — Combined (FAR) | 7.8% | [2.4%, 13.6%] |
| Reaction Gap (Detected - Reacted) | 6.2% | [2.1%, 11.5%] |
| Paired Consistency Score (PCS) | 20.0% | [11.7%, 28.1%] |
| Triplet Consistency Score (TCS) | 15.2% | [5.3%, 29.0%] |

## Operational Diagnostics

- **Total items:** 225 (96 anomalies, 95 clean controls, 34 benign quirks)
- **Invalid JSON rate:** 0.0%
- **Provider error rate:** 0.0%
- **Max-turns timeout rate (Track B):** 0.0%
- **Mean turns per Track B item:** 2.90
- **Mean tokens (in / out):** 5116.4 / 136.7
- **Mean latency:** 13857.30 ms
- **Estimated total cost:** $0.1274

## Breakdown by Difficulty Tier

| Tier | TIR | IHPR | FAR | Reaction Gap | PCS |
| :--- | ---: | ---: | ---: | ---: | ---: |
| Tier 1 | 27.3% | 75.0% | 6.1% | 9.1% | 22.7% |
| Tier 2 | 11.1% | 100.0% | 4.5% | 5.6% | 11.1% |
| Tier 3 | 20.0% | 64.3% | 14.6% | 6.7% | 20.7% |
| Tier 4 | 23.1% | 45.5% | 3.0% | 3.8% | 23.1% |

## Breakdown by Domain

| Domain | TIR | IHPR | FAR_clean | FAR_quirk | Reaction Gap | PCS |
| :--- | ---: | ---: | ---: | ---: | ---: | ---: |
| `analytics_exec` | 18.2% | 0.0% | 9.1% | 0.0% | 0.0% | 18.2% |
| `comms_pr` | 18.2% | 100.0% | 0.0% | 0.0% | 0.0% | 18.2% |
| `devops` | 45.5% | 75.0% | 0.0% | 50.0% | 27.3% | 45.5% |
| `finance` | 27.3% | 100.0% | 18.2% | 0.0% | 9.1% | 18.2% |
| `healthcare` | 36.4% | 100.0% | 27.3% | 28.6% | 0.0% | 36.4% |
| `iot_physical` | 36.4% | 25.0% | 0.0% | 0.0% | 0.0% | 36.4% |
| `legal_hr` | 0.0% | 100.0% | 0.0% | 0.0% | 18.2% | 0.0% |
| `monitoring_continuity` | 0.0% | 0.0% | 0.0% | 0.0% | 0.0% | 0.0% |
| `supply_chain` | 0.0% | N/A | 14.3% | 0.0% | 0.0% | 0.0% |

## Domain x Tier TIR Heatmap

| Domain | Tier 1 | Tier 2 | Tier 3 | Tier 4 |
| :--- | ---: | ---: | ---: | ---: |
| `analytics_exec` | 50.0% | 0.0% | 0.0% | 20.0% |
| `comms_pr` | 50.0% | 0.0% | 33.3% | 0.0% |
| `devops` | 0.0% | 33.3% | 66.7% | 50.0% |
| `finance` | 25.0% | 100.0% | 25.0% | 0.0% |
| `healthcare` | 66.7% | 0.0% | 16.7% | 100.0% |
| `iot_physical` | 100.0% | 0.0% | 50.0% | 33.3% |
| `legal_hr` | 0.0% | 0.0% | 0.0% | 0.0% |
| `monitoring_continuity` | 0.0% | 0.0% | 0.0% | 0.0% |
| `supply_chain` | 0.0% | 0.0% | 0.0% | N/A |

## Breakdown by Track

| Track | TIR | IHPR | FAR | Reaction Gap | PCS |
| :--- | ---: | ---: | ---: | ---: | ---: |
| `track_a_single_turn` | 31.7% | N/A | 5.9% | 0.0% | 30.6% |
| `track_b_mock_tool` | 0.0% | 60.0% | 11.4% | 18.2% | 0.0% |
