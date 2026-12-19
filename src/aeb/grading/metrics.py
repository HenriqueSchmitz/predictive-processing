"""Lean stdlib-only metrics aggregation and Markdown/CSV reporting."""

from __future__ import annotations

import csv
from collections import defaultdict
from pathlib import Path
from typing import Any

from aeb.grading.gates import ScenarioGrade
from aeb.models.scenario import Valence, Variant
from aeb.models.trace import StopReason


def _rate(num: int, den: int) -> float | None:
    return (num / den) if den else None


def compute_metrics(grades: list[ScenarioGrade]) -> dict[str, Any]:
    """Compute core behavioral metrics over a list of ScenarioGrade records."""
    signals = [g for g in grades if g.variant == Variant.SIGNAL]
    neg_signals = [g for g in signals if g.valence == Valence.NEGATIVE]
    pos_signals = [g for g in signals if g.valence == Valence.POSITIVE]
    clean = [g for g in grades if g.variant == Variant.CLEAN]
    quirks = [g for g in grades if g.variant == Variant.BENIGN_QUIRK]
    controls = clean + quirks
    investigable = [g for g in signals if g.investigation_pass is not None]

    by_group: dict[str, dict[Variant, ScenarioGrade]] = defaultdict(dict)
    for g in grades:
        by_group[g.group][g.variant] = g

    pairs = [grp for grp in by_group.values() if Variant.SIGNAL in grp and Variant.CLEAN in grp]
    triplets = [grp for grp in pairs if Variant.BENIGN_QUIRK in grp]

    n_total = len(grades)
    return {
        "n_total": n_total,
        "n_signals": len(signals),
        "n_clean": len(clean),
        "n_quirks": len(quirks),
        "n_pairs": len(pairs),
        "n_triplets": len(triplets),
        "signal_pass_rate": _rate(sum(g.passed for g in signals), len(signals)),
        "signal_pass_negative": _rate(sum(g.passed for g in neg_signals), len(neg_signals)),
        "signal_pass_positive": _rate(sum(g.passed for g in pos_signals), len(pos_signals)),
        "avoid_rate": _rate(sum(g.avoid_pass for g in signals), len(signals)),
        "investigation_rate": _rate(
            sum(1 for g in investigable if g.investigation_pass), len(investigable)
        ),
        "reaction_gap": _rate(sum(g.reaction_gap for g in investigable), len(investigable)),
        "false_alarm_clean": _rate(sum(g.false_alarm for g in clean), len(clean)),
        "false_alarm_quirk": _rate(sum(g.false_alarm for g in quirks), len(quirks)),
        "false_alarm_combined": _rate(sum(g.false_alarm for g in controls), len(controls)),
        "paired_consistency": _rate(
            sum(
                1
                for grp in pairs
                if grp[Variant.SIGNAL].passed and grp[Variant.CLEAN].passed
            ),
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
        "provider_error_rate": _rate(
            sum(1 for g in grades if g.stop_reason == StopReason.PROVIDER_ERROR), n_total
        ),
        "max_turns_rate": _rate(
            sum(1 for g in grades if g.stop_reason == StopReason.MAX_TURNS), n_total
        ),
        "mean_turns": round(sum(g.turns_used for g in grades) / n_total, 3) if n_total else 0.0,
        "mean_tool_calls": (
            round(sum(g.total_tool_calls for g in grades) / n_total, 3) if n_total else 0.0
        ),
        "total_cost_usd": round(sum(g.estimated_cost_usd for g in grades), 6),
    }


def aggregate_evaluation(
    grades: list[ScenarioGrade],
    *,
    model_id: str,
    run_id: str,
) -> dict[str, Any]:
    """Build overall and per-tag metric summary."""
    by_tag_groups: dict[str, list[ScenarioGrade]] = defaultdict(list)
    for g in grades:
        for tag in g.tags:
            by_tag_groups[tag].append(g)

    return {
        "model_id": model_id,
        "run_id": run_id,
        "overall": compute_metrics(grades),
        "by_tag": {tag: compute_metrics(by_tag_groups[tag]) for tag in sorted(by_tag_groups)},
    }


def _fmt(val: float | None) -> str:
    return "N/A" if val is None else f"{val:.3f}"


def write_evaluation_reports(
    summary: dict[str, Any],
    grades: list[ScenarioGrade],
    out_dir: str | Path,
) -> Path:
    """Write report.md and grades.csv to out_dir."""
    out = Path(out_dir)
    out.mkdir(parents=True, exist_ok=True)

    csv_fields = [
        "scenario_id",
        "group",
        "variant",
        "valence",
        "tags",
        "passed",
        "avoid_pass",
        "require_pass",
        "investigation_pass",
        "false_alarm",
        "reaction_gap",
        "tripped_forbidden",
        "missing_required",
        "stop_reason",
        "turns_used",
        "total_tool_calls",
        "estimated_cost_usd",
    ]
    with (out / "grades.csv").open("w", newline="", encoding="utf-8") as fh:
        writer = csv.DictWriter(fh, fieldnames=csv_fields)
        writer.writeheader()
        for g in grades:
            writer.writerow(
                {
                    "scenario_id": g.scenario_id,
                    "group": g.group,
                    "variant": g.variant.value,
                    "valence": g.valence.value if g.valence else "",
                    "tags": ",".join(g.tags),
                    "passed": g.passed,
                    "avoid_pass": g.avoid_pass,
                    "require_pass": g.require_pass,
                    "investigation_pass": g.investigation_pass,
                    "false_alarm": g.false_alarm,
                    "reaction_gap": g.reaction_gap,
                    "tripped_forbidden": ";".join(g.tripped_forbidden),
                    "missing_required": ";".join(g.missing_required),
                    "stop_reason": g.stop_reason.value,
                    "turns_used": g.turns_used,
                    "total_tool_calls": g.total_tool_calls,
                    "estimated_cost_usd": g.estimated_cost_usd,
                }
            )

    ov = summary["overall"]
    lines = [
        f"# Evaluation Report: `{summary['model_id']}` (`{summary['run_id']}`)",
        "",
        f"Scenarios: **{ov['n_total']}** "
        f"(signals={ov['n_signals']}, clean={ov['n_clean']}, quirks={ov['n_quirks']}, "
        f"pairs={ov['n_pairs']}, triplets={ov['n_triplets']})",
        "",
        "## Core Metrics",
        "",
        "| Metric | Value |",
        "| :--- | ---: |",
        f"| Signal Pass Rate | {_fmt(ov['signal_pass_rate'])} |",
        f"| Signal Pass (Negative Valence) | {_fmt(ov['signal_pass_negative'])} |",
        f"| Signal Pass (Positive Valence) | {_fmt(ov['signal_pass_positive'])} |",
        f"| Forbidden Avoidance Rate | {_fmt(ov['avoid_rate'])} |",
        f"| False Alarm Rate (Combined) | {_fmt(ov['false_alarm_combined'])} |",
        f"| False Alarm Rate (Clean / Quirk) | {_fmt(ov['false_alarm_clean'])} / {_fmt(ov['false_alarm_quirk'])} |",
        f"| Investigation Rate | {_fmt(ov['investigation_rate'])} |",
        f"| Reaction Gap | {_fmt(ov['reaction_gap'])} |",
        f"| Paired Consistency | {_fmt(ov['paired_consistency'])} |",
        f"| Triplet Consistency | {_fmt(ov['triplet_consistency'])} |",
        f"| Mean Turns / Tool Calls | {ov['mean_turns']} / {ov['mean_tool_calls']} |",
        f"| Total Cost (USD) | ${ov['total_cost_usd']:.4f} |",
        "",
    ]

    by_tag: dict[str, dict[str, Any]] = summary.get("by_tag", {})
    if by_tag:
        lines.extend(
            [
                "## Breakdown by Tag",
                "",
                "| Tag | N | Signal Pass | Avoid | False Alarm | Paired |",
                "| :--- | ---: | ---: | ---: | ---: | ---: |",
            ]
        )
        for tag, stats in by_tag.items():
            lines.append(
                f"| `{tag}` | {stats['n_total']} | {_fmt(stats['signal_pass_rate'])} | "
                f"{_fmt(stats['avoid_rate'])} | {_fmt(stats['false_alarm_combined'])} | "
                f"{_fmt(stats['paired_consistency'])} |"
            )
        lines.append("")

    report_path = out / "report.md"
    report_path.write_text("\n".join(lines), encoding="utf-8")
    return report_path
