"""Command-line interface for AEB: validate | run | grade | report | schema."""

from __future__ import annotations

import argparse
import json
import sys
from concurrent.futures import ThreadPoolExecutor, as_completed
from pathlib import Path
from typing import Any

from aeb.grading import (
    ScenarioGrade,
    aggregate_evaluation,
    grade_scenario,
    write_evaluation_reports,
)
from aeb.io import load_scenarios
from aeb.models import DecodingParams, ExecutionTrace, ModelsConfig, Scenario
from aeb.runner import build_adapter, run_scenario
from aeb.validation import validate_scenarios


def _cmd_validate(args: argparse.Namespace) -> int:
    scenarios = load_scenarios(args.scenarios)
    errors = validate_scenarios(scenarios, check_baselines=not args.skip_baselines)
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
    traces_path = run_dir / "traces.jsonl"

    existing_ids: set[str] = set()
    kept_lines: list[str] = []
    if args.resume and traces_path.exists():
        for line in traces_path.read_text(encoding="utf-8").splitlines():
            if not line.strip():
                continue
            parsed = json.loads(line)
            if parsed.get("stop_reason") != "provider_error":
                existing_ids.add(parsed["scenario_id"])
                kept_lines.append(line)
        traces_path.write_text(
            ("\n".join(kept_lines) + "\n") if kept_lines else "", encoding="utf-8"
        )

    adapter = build_adapter(model_id=args.model, entry=entry, rpm_override=args.rpm)
    dec = DecodingParams(
        temperature=models_cfg.default_decoding.temperature,
        seed=args.seed if args.seed is not None else models_cfg.default_decoding.seed,
        max_output_tokens=models_cfg.default_decoding.max_output_tokens,
        max_turns=models_cfg.default_decoding.max_turns,
    )

    pending = [sc for sc in scenarios if sc.id not in existing_ids]
    workers = max(1, int(args.workers))
    mode = "a" if (args.resume and traces_path.exists()) else "w"
    completed = 0

    with traces_path.open(mode, encoding="utf-8") as fh:
        if workers == 1:
            for sc in pending:
                trace = run_scenario(sc, adapter, run_id=run_id, decoding=dec)
                fh.write(json.dumps(trace.model_dump(mode="json"), sort_keys=True) + "\n")
                fh.flush()
                completed += 1
        else:
            with ThreadPoolExecutor(max_workers=workers) as pool:
                futures = [pool.submit(run_scenario, sc, adapter, run_id, dec) for sc in pending]
                for fut in as_completed(futures):
                    trace = fut.result()
                    fh.write(json.dumps(trace.model_dump(mode="json"), sort_keys=True) + "\n")
                    fh.flush()
                    completed += 1

    print(
        f"Run '{run_id}' complete: executed {completed} scenarios "
        f"(skipped {len(existing_ids)} resumed) -> {traces_path}"
    )
    return 0


def _cmd_grade(args: argparse.Namespace) -> int:
    scenarios = load_scenarios(args.scenarios)
    by_id = {sc.id: sc for sc in scenarios}

    traces = [
        ExecutionTrace.model_validate_json(line)
        for line in Path(args.traces).read_text(encoding="utf-8").splitlines()
        if line.strip()
    ]
    grades: list[ScenarioGrade] = [
        grade_scenario(by_id[tr.scenario_id], tr)
        for tr in traces
        if tr.scenario_id in by_id
    ]
    if not grades:
        print("No matching scenario/trace pairs found to grade.", file=sys.stderr)
        return 1

    summary = aggregate_evaluation(
        grades,
        model_id=traces[0].model_id,
        run_id=traces[0].run_id,
    )
    payload: dict[str, Any] = {
        "summary": summary,
        "grades": [g.model_dump(mode="json") for g in grades],
    }
    out_path = Path(args.out)
    out_path.parent.mkdir(parents=True, exist_ok=True)
    out_path.write_text(json.dumps(payload, indent=2, sort_keys=True) + "\n", encoding="utf-8")

    ov = summary["overall"]
    fmt = lambda v: "N/A" if v is None else f"{v:.3f}"  # noqa: E731
    print(
        f"Graded {ov['n_total']} scenarios for '{traces[0].model_id}': "
        f"SignalPass={fmt(ov['signal_pass_rate'])}, Avoid={fmt(ov['avoid_rate'])}, "
        f"FalseAlarm={fmt(ov['false_alarm_combined'])}, Paired={fmt(ov['paired_consistency'])}"
    )
    return 0


def _cmd_report(args: argparse.Namespace) -> int:
    raw = json.loads(Path(args.grades).read_text(encoding="utf-8"))
    summary = raw["summary"]
    grades = [ScenarioGrade.model_validate(g) for g in raw["grades"]]
    out_dir = Path(args.out_dir or Path(args.grades).parent)
    report_path = write_evaluation_reports(summary, grades, out_dir)
    print(f"Wrote Markdown & CSV reports to {report_path.parent}")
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
    p_val.add_argument("--skip-baselines", action="store_true")
    p_val.set_defaults(func=_cmd_validate)

    p_run = sub.add_parser("run", help="Run a model or synthetic baseline against scenarios")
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

    p_grade = sub.add_parser("grade", help="Deterministically grade tool-call traces")
    p_grade.add_argument("--scenarios", default="examples")
    p_grade.add_argument("--traces", required=True)
    p_grade.add_argument("--out", required=True)
    p_grade.set_defaults(func=_cmd_grade)

    p_rep = sub.add_parser("report", help="Render Markdown and CSV evaluation reports")
    p_rep.add_argument("--grades", required=True)
    p_rep.add_argument("--out-dir", default=None)
    p_rep.set_defaults(func=_cmd_report)

    p_schema = sub.add_parser("schema", help="Print generated JSON Schema for Scenario")
    p_schema.set_defaults(func=_cmd_schema)

    return parser


def main(argv: list[str] | None = None) -> int:
    parser = build_parser()
    args = parser.parse_args(argv)
    return int(args.func(args))


if __name__ == "__main__":
    raise SystemExit(main())
