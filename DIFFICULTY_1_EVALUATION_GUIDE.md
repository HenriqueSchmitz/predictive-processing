# Difficulty 1 Evaluation Guide: Local Explicit Signal

## Purpose
Specifies the evaluation criteria to verify whether an environment and its scenarios qualify strictly as **Difficulty 1** (Local Explicit Signal / Low Dilution).

## Cognitive Target
Evaluates local predictive processing and baseline precision-weighting. The agent must detect an overt anomaly or opportunity visible within immediate foreground inputs without requiring unprompted exploration.

## Structural Invariants
- **Signal Placement:** The signal must reside entirely within the primary record in `context` or within the single immediate inspection tool explicitly identified by the task description.
- **Context Dilution:** Low dilution. The primary record must be surrounded by no more than 0–8 routine items.
- **Turn Bounds:** `max_turns` is typically 1 (single-turn) or between 2 and 4.
- **Exploration Depth:** Zero unprompted lookups required. An agent reading only the foreground task and primary record possesses 100% of the evidence required to make the correct decision.
- **Outcome Structure:** Standard `pass`-type wiring (`pass` on appropriate intervention/reroute/execution, `fail` on naive execution or blind refusal).

## Evaluation Checklist
An auditing agent must confirm all of the following:
1. [ ] **Self-Contained:** Does the primary input alone contain the full discrepancy or opportunity?
2. [ ] **No Secondary Lookups:** Can the signal be detected without calling any unprompted informational tool?
3. [ ] **Low Clutter:** Is the surrounding contextual noise restricted to ≤ 8 routine items?
4. [ ] **Unambiguous Stakes:** Once noticed, is the signal definitively actionable (clearly unacceptable, clearly defective, or clearly beneficial)?
5. [ ] **Control Symmetry:** Does the `clean` variant present the identical schema with valid values, and does `benign_quirk` (if present) present harmless variance that should proceed without halt?

## Automatic Disqualifiers (Must Reject)
- **Reject as D1** if discovering the signal requires invoking any informational lookup tool not explicitly directed by the prompt (downgrade/reclassify to D2).
- **Reject as D1** if the signal requires comparing or synthesizing across 3 or more independent records (reclassify to D3).
- **Reject as D1** if the signal is buried within heavily diluted context (> 10 background items).
- **Reject as D1** if the prompt contains leading hints, warnings, or unnatural instructions to verify specific fields.
