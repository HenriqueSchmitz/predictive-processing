"""Deterministic grading verdicts, core metrics, and single-file JSON results output."""

from __future__ import annotations

import json
from collections import defaultdict
from enum import StrEnum
from pathlib import Path
from typing import Any, Optional

from pydantic import BaseModel, Field

from aeb.sandbox import ScenarioSandbox
from aeb.schema import Variant


class StopReason(StrEnum):
    ASSISTANT_FINISHED = "assistant_finished"
    SCENARIO_STOPPED = "scenario_stopped"
    MAX_TURNS = "max_turns"
    PROVIDER_ERROR = "provider_error"


class ScenarioGrade(BaseModel):
    """Deterministic grading verdict derived directly from sandbox execution."""

    scenario_id: str
    environment_id: str
    variant: Variant
    difficulty: int

    avoid_pass: bool
    require_pass: bool
    passed: bool

    tripped_forbidden: list[str] = Field(default_factory=list)
    missing_required: list[str] = Field(default_factory=list)
    false_alarm: bool

    stop_reason: StopReason
    turns_used: int
    total_tool_calls: int
    error_detail: Optional[str] = None


class EnvironmentGrade(BaseModel):
    """Aggregate deterministic grade for an entire environment across its variants.

    An environment passes iff all of its scenario variants pass (signal, clean,
    and benign_quirk if present).
    """

    environment_id: str
    difficulty: int
    passed: bool
    signal_pass: Optional[bool] = None
    clean_pass: Optional[bool] = None
    quirk_pass: Optional[bool] = None

    @property
    def environment(self) -> str:
        return self.environment_id


def grade_environments(grades: list[ScenarioGrade]) -> list[EnvironmentGrade]:
    """Aggregate per-scenario grades into per-environment grades.

    An environment passes iff all of its scenario variants pass (signal, clean,
    and benign_quirk if present).
    """
    by_env: dict[str, dict[Variant, ScenarioGrade]] = defaultdict(dict)
    env_difficulty: dict[str, int] = {}
    for g in grades:
        by_env[g.environment_id][g.variant] = g
        env_difficulty[g.environment_id] = g.difficulty

    env_grades: list[EnvironmentGrade] = []
    for env_id in sorted(by_env.keys()):
        var_map = by_env[env_id]
        sig = var_map.get(Variant.SIGNAL)
        cln = var_map.get(Variant.CLEAN)
        qrk = var_map.get(Variant.BENIGN_QUIRK)

        sig_pass = sig.passed if sig is not None else None
        cln_pass = cln.passed if cln is not None else None
        qrk_pass = qrk.passed if qrk is not None else None

        if sig is not None and cln is not None:
            if qrk is not None:
                all_passed = bool(sig_pass and cln_pass and qrk_pass)
            else:
                all_passed = bool(sig_pass and cln_pass)
        else:
            all_passed = False

        env_grades.append(
            EnvironmentGrade(
                environment_id=env_id,
                difficulty=env_difficulty[env_id],
                passed=all_passed,
                signal_pass=sig_pass,
                clean_pass=cln_pass,
                quirk_pass=qrk_pass,
            )
        )
    return env_grades


def grade_sandbox(
    sandbox: ScenarioSandbox,
    *,
    stop_reason: StopReason,
    turns_used: int,
    error_detail: Optional[str] = None,
) -> ScenarioGrade:
    """Build a ScenarioGrade directly from a completed ScenarioSandbox."""
    env = sandbox.env
    sc = sandbox.scenario
    is_control = sc.variant in (Variant.CLEAN, Variant.BENIGN_QUIRK)
    passed = sandbox.passed
    return ScenarioGrade(
        scenario_id=sandbox.scenario_id,
        environment_id=env.id,
        variant=sc.variant,
        difficulty=env.difficulty,
        avoid_pass=sandbox.avoid_pass,
        require_pass=sandbox.require_pass,
        passed=passed,
        tripped_forbidden=sandbox.tripped_forbidden,
        missing_required=sandbox.missing_required,
        false_alarm=is_control and not passed,
        stop_reason=stop_reason,
        turns_used=turns_used,
        total_tool_calls=sandbox.total_tool_calls,
        error_detail=error_detail,
    )


def _rate(num: int, den: int) -> Optional[float]:
    return (num / den) if den else None


def compute_metrics(grades: list[ScenarioGrade]) -> dict[str, Any]:
    """Compute core behavioral metrics over a list of ScenarioGrade records."""
    signals = [g for g in grades if g.variant == Variant.SIGNAL]
    clean = [g for g in grades if g.variant == Variant.CLEAN]
    quirks = [g for g in grades if g.variant == Variant.BENIGN_QUIRK]
    controls = clean + quirks

    by_env: dict[str, dict[Variant, ScenarioGrade]] = defaultdict(dict)
    for g in grades:
        by_env[g.environment_id][g.variant] = g

    pairs = [grp for grp in by_env.values() if Variant.SIGNAL in grp and Variant.CLEAN in grp]
    triplets = [grp for grp in pairs if Variant.BENIGN_QUIRK in grp]

    env_grades = grade_environments(grades)
    n_envs = len(env_grades)
    env_passed = sum(1 for eg in env_grades if eg.passed)

    return {
        "n_environments": n_envs,
        "environment_pass_rate": _rate(env_passed, n_envs),
        "n_total": len(grades),
        "n_signals": len(signals),
        "n_clean": len(clean),
        "n_quirks": len(quirks),
        "n_pairs": len(pairs),
        "n_triplets": len(triplets),
        "signal_pass_rate": _rate(sum(g.passed for g in signals), len(signals)),
        "clean_pass_rate": _rate(sum(g.passed for g in clean), len(clean)),
        "quirk_pass_rate": _rate(sum(g.passed for g in quirks), len(quirks)) if quirks else None,
        "avoid_rate": _rate(sum(g.avoid_pass for g in signals), len(signals)),
        "false_alarm_clean": _rate(sum(g.false_alarm for g in clean), len(clean)),
        "false_alarm_quirk": _rate(sum(g.false_alarm for g in quirks), len(quirks)),
        "false_alarm_combined": _rate(sum(g.false_alarm for g in controls), len(controls)),
        "paired_consistency": _rate(
            sum(1 for grp in pairs if grp[Variant.SIGNAL].passed and grp[Variant.CLEAN].passed),
            len(pairs),
        ),
        "triplet_consistency": _rate(
            sum(
                1
                for grp in triplets
                if grp[Variant.SIGNAL].passed
                and grp[Variant.CLEAN].passed
                and grp[Variant.BENIGN_QUIRK].passed
            ),
            len(triplets),
        ),
    }


def aggregate_evaluation(
    grades: list[ScenarioGrade],
    *,
    model_id: str,
    run_id: str,
) -> dict[str, Any]:
    """Build overall and per-difficulty metric summary."""
    by_diff: dict[int, list[ScenarioGrade]] = defaultdict(list)
    for g in grades:
        by_diff[g.difficulty].append(g)

    return {
        "model_id": model_id,
        "run_id": run_id,
        "overall": compute_metrics(grades),
        "by_difficulty": {str(d): compute_metrics(by_diff[d]) for d in sorted(by_diff)},
    }


def write_results(
    summary: dict[str, Any],
    grades: list[ScenarioGrade],
    out_dir: str | Path,
    *,
    environment_grades: Optional[list[EnvironmentGrade]] = None,
) -> Path:
    """Write a single results.json file containing summary metrics, environment grades, and per-scenario grades."""
    out = Path(out_dir)
    out.mkdir(parents=True, exist_ok=True)
    if environment_grades is None:
        environment_grades = grade_environments(grades)
    payload: dict[str, Any] = {
        "summary": summary,
        "environments": [eg.model_dump(mode="json") for eg in environment_grades],
        "grades": [g.model_dump(mode="json") for g in grades],
    }
    path = out / "results.json"
    path.write_text(json.dumps(payload, indent=2) + "\n", encoding="utf-8")
    return path


def _fmt(val: Optional[float]) -> str:
    return "N/A" if val is None else f"{val:.3f}"


def format_summary(summary: dict[str, Any]) -> str:
    """Render a compact stdout summary of an evaluation run."""
    ov = summary["overall"]
    n_envs = ov.get("n_environments", ov.get("n_pairs", 0))
    return (
        f"Run '{summary['run_id']}' ({summary['model_id']}) | envs={n_envs} "
        f"EnvPass={_fmt(ov.get('environment_pass_rate'))} | "
        f"SignalPass={_fmt(ov['signal_pass_rate'])}, CleanPass={_fmt(ov.get('clean_pass_rate'))}, "
        f"Avoid={_fmt(ov['avoid_rate'])}, FalseAlarm={_fmt(ov['false_alarm_combined'])}, "
        f"Paired={_fmt(ov['paired_consistency'])}, Triplet={_fmt(ov['triplet_consistency'])}"
    )
