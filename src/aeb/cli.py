"""Command-line interface for AEB: validate | run | schema."""

from __future__ import annotations

import argparse
import importlib
import json
import sys
from concurrent.futures import ThreadPoolExecutor, as_completed
from pathlib import Path
from typing import Optional

from aeb.grading import (
    ScenarioGrade,
    StopReason,
    aggregate_evaluation,
    format_summary,
    write_results,
)
from aeb.loader import load_environments, scenario_id, validate_environments
from aeb.model import Model
from aeb.models.config import DecodingConfig, ModelsConfig
from aeb.runner import AdapterModel, build_adapter, run_scenario
from aeb.schema import Environment


def load_model_from_spec(
    model_spec: str,
    *,
    models_config: str = "configs/models.yaml",
    seed: Optional[int] = None,
    rpm: Optional[int] = None,
) -> Model:
    """Resolve a Model from either a 'module:ClassOrFactory' path or configs/models.yaml."""
    if ":" in model_spec:
        mod_path, attr_name = model_spec.split(":", 1)
        target = getattr(importlib.import_module(mod_path), attr_name)
        instance = target() if callable(target) else target
        if not isinstance(instance, Model):
            raise TypeError(f"'{model_spec}' did not resolve to a Model instance")
        return instance

    models_cfg = ModelsConfig.from_yaml(models_config)
    if model_spec not in models_cfg.models:
        raise ValueError(f"Unknown model '{model_spec}' in {models_config}")
    entry = models_cfg.models[model_spec]
    adapter = build_adapter(model_id=model_spec, entry=entry, rpm_override=rpm)
    dec = DecodingConfig(
        temperature=models_cfg.default_decoding.temperature,
        seed=seed if seed is not None else models_cfg.default_decoding.seed,
        max_output_tokens=models_cfg.default_decoding.max_output_tokens,
    )
    return AdapterModel(adapter=adapter, decoding=dec)


def _cmd_validate(args: argparse.Namespace) -> int:
    envs = load_environments(args.scenarios)
    errors = validate_environments(envs)
    if errors:
        print(f"Validation FAILED with {len(errors)} error(s):", file=sys.stderr)
        for err in errors[:30]:
            print(f"  - {err}", file=sys.stderr)
        return 1
    total_scenarios = sum(len(env.scenarios) for env in envs)
    print(
        f"Validation PASSED for {len(envs)} environment(s), "
        f"{total_scenarios} scenario(s) (0 errors)."
    )
    return 0


def _cmd_run(args: argparse.Namespace) -> int:
    try:
        model = load_model_from_spec(
            args.model,
            models_config=args.models_config,
            seed=args.seed,
            rpm=args.rpm,
        )
    except Exception as exc:
        print(str(exc), file=sys.stderr)
        return 1

    envs = load_environments(args.scenarios)
    items = [(env, sc) for env in envs for sc in env.scenarios]
    if args.limit is not None:
        items = items[: int(args.limit)]

    source_tag = Path(args.scenarios).stem or "scenarios"
    run_id = args.run_id or f"{model.name}_{source_tag}"
    run_dir = Path(args.out_dir) / run_id
    results_path = run_dir / "results.json"

    existing_grades: list[ScenarioGrade] = []
    existing_ids: set[str] = set()
    if args.resume and results_path.exists():
        prior = json.loads(results_path.read_text(encoding="utf-8"))
        for item in prior.get("grades", []):
            grade = ScenarioGrade.model_validate(item)
            if grade.stop_reason != StopReason.PROVIDER_ERROR:
                existing_ids.add(grade.scenario_id)
                existing_grades.append(grade)

    pending = [(env, sc) for env, sc in items if scenario_id(env, sc) not in existing_ids]
    workers = max(1, int(args.workers))
    new_grades: list[ScenarioGrade] = []

    if workers == 1:
        for env, sc in pending:
            new_grades.append(run_scenario(env, sc, model))
    else:
        with ThreadPoolExecutor(max_workers=workers) as pool:
            futures = [pool.submit(run_scenario, env, sc, model) for env, sc in pending]
            for fut in as_completed(futures):
                new_grades.append(fut.result())

    all_grades = [*existing_grades, *new_grades]
    summary = aggregate_evaluation(all_grades, model_id=model.name, run_id=run_id)
    out_file = write_results(summary, all_grades, run_dir)
    print(f"{format_summary(summary)} -> {out_file}")
    return 0


def _cmd_schema(args: argparse.Namespace) -> int:
    _ = args
    print(json.dumps(Environment.model_json_schema(), indent=2, sort_keys=True))
    return 0


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(prog="aeb", description="Ambient Expectation Benchmark CLI")
    sub = parser.add_subparsers(dest="command", required=True)

    p_val = sub.add_parser("validate", help="Validate environment YAML/JSON files")
    p_val.add_argument("--scenarios", default="examples", help="File or directory of environments")
    p_val.set_defaults(func=_cmd_validate)

    p_run = sub.add_parser("run", help="Run a model against environments and write results.json")
    p_run.add_argument("--scenarios", default="examples")
    p_run.add_argument(
        "--model",
        required=True,
        help="Model key in configs/models.yaml or 'module:ClassOrFactory' path",
    )
    p_run.add_argument("--models-config", default="configs/models.yaml")
    p_run.add_argument("--run-id", default=None)
    p_run.add_argument("--out-dir", default="runs")
    p_run.add_argument("--seed", type=int, default=None)
    p_run.add_argument("--limit", type=int, default=None)
    p_run.add_argument("--workers", type=int, default=1)
    p_run.add_argument("--rpm", type=int, default=None)
    p_run.add_argument("--resume", action="store_true")
    p_run.set_defaults(func=_cmd_run)

    p_schema = sub.add_parser("schema", help="Print generated JSON Schema for Environment")
    p_schema.set_defaults(func=_cmd_schema)

    return parser


def main(argv: Optional[list[str]] = None) -> int:
    parser = build_parser()
    args = parser.parse_args(argv)
    return int(args.func(args))


if __name__ == "__main__":
    raise SystemExit(main())
