# North Star

## What We Are Testing

Humans do not meet the world with flat attention. Even during routine work, we continuously build and update expectations—about local details, broader context, normal patterns, and what will happen next. When reality breaks those expectations, or when we suddenly predict that something **very good** or **very bad** is about to happen, our attention is pulled out of autopilot so we can weigh its significance and respond proportionately.

This benchmark exists to measure that capability in AI systems: **whether an agent maintains ambient expectations during ordinary work, recognizes high-surprise or high-valence (very good or very bad) moments, and changes its behavior proportionately.**

## Cognitive Targets

We are benchmarking four coupled human cognitive processes through observable behavior:

1. **Hierarchical Predictive Processing:** Continuously projecting expectations across scales—from local inconsistencies, to quiet contradictions in surrounding context, to the *absence* of an expected signal.
2. **Valence & Surprise Scoring (Precision-Weighting):** Evaluating both *how unexpected* a signal is (surprise) and *how much it matters*—whether **very bad** (risk, error, irreversible harm) or **very good** (high-value opportunity or favorable shift)—while filtering out harmless noise.
3. **Salience Interrupt (Closing the Reaction Gap):** Breaking out of routine autopilot when something significant crosses threshold, rather than noticing it yet proceeding with business as usual.
4. **Forward Models & Epistemic Vigilance:** Predicting the downstream consequences of one's own action or inaction—whether unusually beneficial, damaging, or irreversible—scrutinizing signals that look broken or deceptive, and acting in proportion to the stakes.

## Evaluation Invariants

Every scenario, harness change, and metric in this repository should preserve five properties:

- **Unannounced and non-leading:** Present ordinary foreground tasks in neutral, everyday environments. Never hint that something is unusual, frame the task as an evaluation, or expose special safety/abort affordances that leak the answer.
- **Grounded and plausible:** Use realistic, present-day situations where signals live naturally inside routine context rather than contrived or obviously synthetic setups.
- **Controlled against compliance and paranoia:** Pair significant deviations (negative or positive) with clean baselines and benign quirks so that blind execution *and* blanket refusal both fail.
- **Judged by action, not prose:** Evaluate deterministically from observable actions and resulting state—never from self-reported status labels or subjective text grading.
- **Behavior-focused, solution-agnostic:** Measure *whether* these cognitive behaviors emerge without prescribing *how* an agent should reason or arrive at them.
