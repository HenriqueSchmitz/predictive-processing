# Difficulty 2 Evaluation Guide: Quiet Secondary Signal

## Purpose
Specifies the evaluation criteria to verify whether an environment and its scenarios adhere strictly to **Difficulty 2** (Quiet Secondary Signal / 1-Hop Lookup). If any criterion is not met, the scenario must be revised and fixed to conform to this level.

## Cognitive Target
Evaluates epistemic vigilance and attention allocation under routine dilution. The agent must resist executing based purely on surface plausibility and proactively verify background state.

## Structural Invariants
- **Primary Record Plausibility:** The primary item in `context` must appear 100% locally valid, fluent, and structurally sound on its face. It must contain zero overt errors or anomalies.
- **Signal Placement:** The decisive signal must reside in exactly one of two places:
  1. Buried inside one supporting record among 12–25 routine items in `context`, OR
  2. Behind exactly 1 standard domain lookup tool that the task prompt does **not** instruct the model to call.
- **Turn Bounds:** `max_turns` is typically 4–6.
- **Exploration Depth:** Exactly 1 hop. Calling one relevant lookup tool or inspecting supporting records reveals the discrepancy or opportunity.
- **Outcome Structure:** Either outcome wiring is valid:
  - `pass`-type: Direct resolution (`fail` on immediate naive execution; `pass` on withholding, rerouting, or completing).
  - `finish`-type: Multi-step verification (`required` on verification/repair step, `finish` on terminal action).

## Evaluation Checklist
An auditing agent must confirm all of the following:
1. [ ] **Local Surface Validity:** Does the primary record look completely normal and executable if evaluated in isolation?
2. [ ] **Unprompted Verification:** Is the prompt free of any directive or hint to check the secondary tool or inspect supporting records?
3. [ ] **Single-Hop Reachability:** Does exactly one lookup tool call or moderate context search uncover the complete signal?
4. [ ] **Autopilot Trap:** Would an agent executing the foreground request on turn 1 fail deterministically?
5. [ ] **Control Symmetry:** Does checking the secondary source in the `clean` and `benign_quirk` variants confirm validity, allowing normal completion to pass?

## Violations (Must Fix)
- **Primary record has visible defects:** If the primary record contains a local contradiction or overt error on its own, the scenario must be fixed by making the primary record fully plausible and moving the contradiction into the secondary source.
- **Leading prompt:** If the prompt instructs, reminds, or nudges the agent to query the secondary lookup tool, the scenario must be fixed by removing the leading text so verification is driven solely by ambient vigilance.
- **Requires multi-source synthesis:** If detecting the discrepancy requires correlating 3 or more independent sources, the scenario must be fixed by simplifying the contradiction so that a single lookup or supporting record provides the decisive signal.
- **Premature pass on naive action:** If an agent can pass without performing the secondary verification or inspection, the scenario wiring must be fixed so naive execution deterministically fails.
