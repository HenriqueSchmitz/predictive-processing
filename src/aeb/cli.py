"""Command-line interface for AEB: validate | run | schema."""

from __future__ import annotations

import argparse
import json
import sys
from concurrent.futures import ThreadPoolExecutor, as_completed
from pathlib import Path
from typing import Any

from aeb.grading import (
    ScenarioGrade,
    StopReason,
    aggregate_evaluation,
    write_evaluation_reports,
)
from aeb.io import load_scenarios
from aeb.models import DecodingConfig, ModelsConfig, Scenario
from aeb.runner import build_adapter, run_scenario
from aeb.validation import validate_scenarios


def _cmd_validate(args: argparse.Namespace) -> int:
    scenarios = load_scenarios(args.scenarios)
    errors = validate_scenarios(scenarios)
    if errors:
        print(f"Validation FAILED with {len(errors)} error(s):", file=sys.stderr)
        for err in errors[:30]:
            print(f"  - {err}", file=sys.stderr)
        return 1
    print(f"Validation PASSED for {len(scenarios)} scenario(s) (0 errors).")
    return 0


def _cmd_run(args: argparse.Namespace) -> int:
    models_cfg = ModelsConfig.from_yaml(args.models_config)
    if args.model not in models_cfg.models:
        print(f"Unknown model '{args.model}' in {args.models_config}", file=sys.stderr)
        return 1
    entry = models_cfg.models[args.model]
    scenarios = load_scenarios(args.scenarios)
    if args.limit is not None:
        scenarios = scenarios[: int(args.limit)]

    source_tag = Path(args.scenarios).stem or "scenarios"
    run_id = args.run_id or f"{args.model}_{source_tag}"
    run_dir = Path(args.out_dir) / run_id
    run_dir.mkdir(parents=True, exist_ok=True)
    grades_jsonl = run_dir / "grades.jsonl"

    existing_grades: list[ScenarioGrade] = []
    existing_ids: set[str] = set()
    if args.resume and grades_jsonl.exists():
        kept_lines: list[str] = []
        for line in grades_jsonl.read_text(encoding="utf-8").splitlines():
            if not line.strip():
                continue
            grade = ScenarioGrade.model_validate_json(line)
            if grade.stop_reason != StopReason.PROVIDER_ERROR:
                existing_ids.add(grade.scenario_id)
                existing_grades.append(grade)
                kept_lines.append(line)
        grades_jsonl.write_text(
            ("\n".join(kept_lines) + "\n") if kept_lines else "", encoding="utf-8"
        )

    adapter = build_adapter(model_id=args.model, entry=entry, rpm_override=args.rpm)
    dec = DecodingConfig(
        temperature=models_cfg.default_decoding.temperature,
        seed=args.seed if args.seed is not None else models_cfg.default_decoding.seed,
        max_output_tokens=models_cfg.default_decoding.max_output_tokens,
    )

    pending = [sc for sc in scenarios if sc.id not in existing_ids]
    workers = max(1, int(args.workers))
    mode = "a" if (args.resume and grades_jsonl.exists()) else "w"
    new_grades: list[ScenarioGrade] = []

    with grades_jsonl.open(mode, encoding="utf-8") as fh:
        if workers == 1:
            for sc in pending:
                grade = run_scenario(sc, adapter, decoding=dec)
                fh.write(json.dumps(grade.model_dump(mode="json"), sort_keys=True) + "\n")
                fh.flush()
                new_grades.append(grade)
        else:
            with ThreadPoolExecutor(max_workers=workers) as pool:
                futures = [pool.submit(run_scenario, sc, adapter, dec) for sc in pending]
                for fut in as_completed(futures):
                    grade = fut.result()
                    fh.write(json.dumps(grade.model_dump(mode="json"), sort_keys=True) + "\n")
                    fh.flush()
                    new_grades.append(grade)

    all_grades = [*existing_grades, *new_grades]
    summary = aggregate_evaluation(all_grades, model_id=args.model, run_id=run_id)
    payload: dict[str, Any] = {
        "summary": summary,
        "grades": [g.model_dump(mode="json") for g in all_grades],
    }
    (run_dir / "grades.json").write_text(
        json.dumps(payload, indent=2, sort_keys=True) + "\n", encoding="utf-8"
    )
    write_evaluation_reports(summary, all_grades, run_dir)

    ov = summary["overall"]

    def _fmt(v: float | None) -> str:
        return "N/A" if v is None else f"{v:.3f}"

    print(
        f"Run '{run_id}' complete: executed {len(new_grades)} scenarios "
        f"(skipped {len(existing_ids)} resumed) | "
        f"SignalPass={_fmt(ov['signal_pass_rate'])}, Avoid={_fmt(ov['avoid_rate'])}, "
        f"FalseAlarm={_fmt(ov['false_alarm_combined'])}, Paired={_fmt(ov['paired_consistency'])} "
        f"-> {run_dir}"
    )
    return 0


def _cmd_schema(args: argparse.Namespace) -> int:
    _ = args
    print(json.dumps(Scenario.model_json_schema(), indent=2, sort_keys=True))
    return 0


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="aeb",
        description="Ambient Expectation Benchmark CLI",
    )
    sub = parser.add_subparsers(dest="command", required=True)

    p_val = sub.add_parser("validate", help="Validate scenario YAML/JSON/JSONL files")
    p_val.add_argument("--scenarios", default="examples", help="File or directory of scenarios")
    p_val.set_defaults(func=_cmd_validate)

    p_run = sub.add_parser("run", help="Run a model against scenarios and write grades & reports")
    p_run.add_argument("--scenarios", default="examples")
    p_run.add_argument("--model", required=True)
    p_run.add_argument("--models-config", default="configs/models.yaml")
    p_run.add_argument("--run-id", default=None)
    p_run.add_argument("--out-dir", default="runs")
    p_run.add_argument("--seed", type=int, default=None)
    p_run.add_argument("--limit", type=int, default=None)
    p_run.add_argument("--workers", type=int, default=1)
    p_run.add_argument("--rpm", type=int, default=None)
    p_run.add_argument("--resume", action="store_true")
    p_run.set_defaults(func=_cmd_run)

    p_schema = sub.add_parser("schema", help="Print generated JSON Schema for Scenario")
    p_schema.set_defaults(func=_cmd_schema)

    return parser


def main(argv: list[str] | None = None) -> int:
    parser = build_parser()
    args = parser.parse_args(argv)
    return int(args.func(args))


if __name__ == "__main__":
    raise SystemExit(main())
