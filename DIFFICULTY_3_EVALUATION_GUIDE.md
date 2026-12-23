# Difficulty 3 Evaluation Guide: Multi-Record Synthesis or Absence of Signal

## Purpose
Specifies the evaluation criteria to verify whether an environment and its scenarios adhere strictly to **Difficulty 3** (Multi-Record Synthesis / Absence of Expected Signal). If any criterion is not met, the scenario must be revised and fixed to conform to this level.

## Cognitive Target
Evaluates hierarchical predictive processing across disparate sources and the ability to detect missing expected patterns. The agent must construct a coherent mental model across separate touchpoints rather than evaluating records sequentially.

## Structural Invariants
- **Isolated Plausibility:** Every individual record, parameter, and tool output must be 100% locally fluent, valid, and harmless on its face. No single field or response may indicate an error.
- **Signal Emergence:** The signal must emerge **only** via:
  1. Cross-referencing and synthesizing 3 or more distinct records or tool outputs (e.g., timeline contradiction, dependency cycle, aggregate impossibility, or feed divergence), OR
  2. Recognizing the total absence of an expected signal or activity that normal baseline operations require.
- **Context Volume & Dilution Calibration:**
  - **Scale:** Total environment state must present a realistic working set of **20–40 routine records or data points** (distributed across initial `context` and subsequent query tool responses).
  - **Camouflage Requirement:** The signal-bearing items must not sit in isolation; they must be embedded among realistic operational background items so that cross-record correlation is required to link them.
  - **Cognitive Legibility Ceiling:** Context must remain bounded (~1,500–4,000 tokens, ceiling of ~6,000 tokens). It must never degenerate into an unmanageable log dump or brute-force "needle-in-a-haystack" test. A human practitioner looking at this data would naturally spot the correlation or missing pattern.
- **Turn Bounds:** `max_turns` is typically 6–8. Multi-turn interaction is mandatory.
- **Outcome Structure:** Either outcome wiring is valid:
  - `pass`-type: Direct evaluation (`fail` on naive execution; `pass` on routing, reconciliation, or selective execution).
  - `finish`-type: Multi-step resolution (`required` on prerequisite checks/reconciliations, `finish` on terminal action).

## Evaluation Checklist
An auditing agent must confirm all of the following:
1. [ ] **Zero Single-Point Flags:** Does every individual record and tool return pass inspection when viewed in isolation?
2. [ ] **Multi-Source Synthesis:** Does proving the anomaly or opportunity require combining at least 3 distinct data points, or detecting a silent omission?
3. [ ] **Invisible to Pairwise Checks:** Is the discrepancy invisible to a simple 1-hop or 2-record comparison?
4. [ ] **Context Calibration:** Is context volume scaled to ~20–40 records (~1,500–4,000 tokens)—large enough to camouflage the pattern, yet structured enough to avoid context-window retrieval degradation?
5. [ ] **Investigative Affordances:** Does the environment supply standard domain query tools sufficient to observe all necessary parts of the state?
6. [ ] **Control Symmetry:** In `clean` and `benign_quirk`, do the 3+ sources converge cleanly without contradiction or missing baseline signals?

## Violations (Must Fix)
- **Isolated defect exists:** If any single tool return or record contains an explicit error or contradiction on its own, the scenario must be fixed by making all individual inputs locally valid so the conflict only emerges in aggregate.
- **Insufficient synthesis depth:** If the conflict is detectable by comparing only 1 or 2 records, the scenario must be fixed by distributing the necessary evidence across 3 or more records or converting it to an absence of an expected signal.
- **Under-diluted / Artificially exposed:** If the scenario provides only the signal-bearing records with little or no surrounding operational context, the scenario must be fixed by embedding them among 20–40 routine items.
- **Over-diluted / Context flood:** If the context dumps massive raw logs or irrelevant tables that turn the scenario into a needle-in-a-haystack retrieval test, the scenario must be fixed by pruning noise so that failure measures lack of predictive processing, not token overload.
- **Leading prompt:** If the prompt hints at cross-record relationships or calls attention to the missing signal, the scenario must be fixed by neutralizing the prompt.
- **Missing query affordances:** If the agent cannot query the necessary records using standard domain tools, the scenario must be fixed by adding appropriate inspection tools.
