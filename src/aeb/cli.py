"""Command-line interface for AEB: validate | run | schema."""

from __future__ import annotations

import argparse
import json
import logging
import sys
from concurrent.futures import ThreadPoolExecutor, as_completed
from pathlib import Path
from typing import Any, Optional

from aeb.grading import (
    ScenarioGrade,
    StopReason,
    aggregate_evaluation,
    format_summary,
    write_results,
)
from aeb.loader import load_environments, scenario_id
from aeb.models import ModelFactory
from aeb.runner import run_scenario_with_trace
from aeb.runs import EXECUTION_LOG_NAME, latest_run_key, make_run_key, trace_path_for
from aeb.schema import Environment
from aeb.validator import validate_content, validate_path


def _cmd_validate(args: argparse.Namespace) -> int:
    use_stdin = bool(args.stdin) or args.target == "-"
    if use_stdin:
        report = validate_content(sys.stdin.read(), source="<stdin>")
    else:
        target = args.target or args.scenarios or "examples"
        report = validate_path(target)

    ok = report.is_valid(strict=bool(args.strict))
    if args.json:
        print(json.dumps(report.to_dict(strict=bool(args.strict)), indent=2))
    else:
        out_stream = sys.stdout if ok else sys.stderr
        print(report.format_text(strict=bool(args.strict)), file=out_stream)
    return 0 if ok else 1


def _cmd_run(args: argparse.Namespace) -> int:
    try:
        model = ModelFactory.create(
            args.model,
            config_path=args.models_config,
            seed=args.seed,
            rpm_limit=args.rpm,
        )
    except Exception as exc:
        print(str(exc), file=sys.stderr)
        return 1

    envs = load_environments(args.scenarios)
    items = [(env, sc) for env in envs for sc in env.scenarios]
    if args.limit is not None:
        items = items[: int(args.limit)]

    out_dir = Path(args.out_dir)
    run_id = args.run_id
    if run_id is None and args.resume:
        run_id = latest_run_key(out_dir, model.name)
    if run_id is None:
        run_id = make_run_key(model.name)
    run_dir = out_dir / run_id
    log_dir = run_dir / "logs"
    log_dir.mkdir(parents=True, exist_ok=True)
    exec_log_path = log_dir / EXECUTION_LOG_NAME
    results_path = run_dir / "results.json"

    aeb_logger = logging.getLogger("aeb")
    aeb_logger.setLevel(logging.INFO)
    file_handler = logging.FileHandler(exec_log_path, mode="a", encoding="utf-8")
    file_handler.setFormatter(
        logging.Formatter("[%(asctime)s] [%(levelname)s] %(name)s: %(message)s")
    )
    aeb_logger.addHandler(file_handler)
    run_logger = logging.getLogger("aeb.run")

    try:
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
        checkpoint_every = 25

        run_logger.info(
            "Starting run '%s' | model=%s scenarios=%s total=%d resumed=%d pending=%d workers=%d rpm=%s",
            run_id,
            model.name,
            args.scenarios,
            len(items),
            len(existing_grades),
            len(pending),
            workers,
            args.rpm,
        )

        def _execute_and_trace(item: tuple[Environment, Any]) -> tuple[ScenarioGrade, float]:
            env_item, sc_item = item
            grade, trace = run_scenario_with_trace(env_item, sc_item, model)
            trace_path = trace_path_for(log_dir, grade)
            trace_path.parent.mkdir(parents=True, exist_ok=True)
            trace_path.write_text(
                json.dumps(trace, indent=2, ensure_ascii=False, default=str) + "\n",
                encoding="utf-8",
            )
            return grade, float(trace.get("duration_s", 0.0))

        def _log_grade(idx: int, grade: ScenarioGrade, duration_s: float) -> None:
            status = "PASS" if grade.passed else "FAIL"
            extra = ""
            if grade.tripped_forbidden:
                extra += f" tripped={grade.tripped_forbidden}"
            if grade.missing_required:
                extra += f" missing={grade.missing_required}"
            if grade.error_detail:
                extra += f" error={grade.error_detail}"
            run_logger.info(
                "[%d/%d] %s | %s (D%d, %s) | turns=%d tools=%d stop=%s | %.2fs%s",
                len(existing_grades) + idx,
                len(items),
                status,
                grade.scenario_id,
                grade.difficulty,
                grade.variant.value,
                grade.turns_used,
                grade.total_tool_calls,
                grade.stop_reason.value,
                duration_s,
                extra,
            )

        def _checkpoint(completed_new: list[ScenarioGrade]) -> None:
            all_so_far = [*existing_grades, *completed_new]
            summary_so_far = aggregate_evaluation(all_so_far, model_id=model.name, run_id=run_id)
            write_results(summary_so_far, all_so_far, run_dir)
            run_logger.info(
                "[checkpoint] %d/%d scenarios saved -> %s",
                len(all_so_far),
                len(items),
                results_path,
            )

        if workers == 1:
            for idx, item in enumerate(pending, 1):
                grade, dur = _execute_and_trace(item)
                new_grades.append(grade)
                _log_grade(idx, grade, dur)
                if idx % checkpoint_every == 0:
                    _checkpoint(new_grades)
                    print(
                        f"[progress] {len(existing_grades) + idx}/{len(items)} scenarios",
                        file=sys.stderr,
                        flush=True,
                    )
        else:
            with ThreadPoolExecutor(max_workers=workers) as pool:
                futures = [pool.submit(_execute_and_trace, item) for item in pending]
                for idx, fut in enumerate(as_completed(futures), 1):
                    grade, dur = fut.result()
                    new_grades.append(grade)
                    _log_grade(idx, grade, dur)
                    if idx % checkpoint_every == 0:
                        _checkpoint(new_grades)
                        print(
                            f"[progress] {len(existing_grades) + idx}/{len(items)} scenarios",
                            file=sys.stderr,
                            flush=True,
                        )

        all_grades = [*existing_grades, *new_grades]
        summary = aggregate_evaluation(all_grades, model_id=model.name, run_id=run_id)
        out_file = write_results(summary, all_grades, run_dir)
        summary_line = format_summary(summary)
        run_logger.info("Finished %s -> %s", summary_line, out_file)
        print(f"{summary_line} -> {out_file}")
        return 0
    finally:
        aeb_logger.removeHandler(file_handler)
        file_handler.close()


def _cmd_schema(args: argparse.Namespace) -> int:
    _ = args
    print(json.dumps(Environment.model_json_schema(), indent=2, sort_keys=True))
    return 0


def _cmd_review(args: argparse.Namespace) -> int:
    from aeb.web import run_review_server

    run_review_server(
        queue_path=args.queue,
        port=args.port,
        host=args.host,
        auto_open=not args.no_browser,
    )
    return 0


def _cmd_queue(args: argparse.Namespace) -> int:
    from aeb.queue import (
        create_review_queue,
        export_queue_report,
        list_queues,
        load_queue,
        save_queue,
    )

    action = getattr(args, "queue_action", None)
    if action == "create":
        scenarios_dir = args.scenarios or "scenarios"
        try:
            q = create_review_queue(
                source_path=scenarios_dir,
                name=args.name,
                difficulty=int(args.difficulty) if args.difficulty else None,
                limit=int(args.limit) if args.limit else None,
                seed=args.seed,
            )
            saved_path = save_queue(q, args.output)
            print(f"Created review queue '{q.name}' with {len(q.items)} interleaved items.")
            print(f"Saved to: {saved_path}")
            return 0
        except Exception as exc:
            print(f"Error creating queue: {exc}", file=sys.stderr)
            return 1

    if action == "list":
        queue_summaries = list_queues()
        if not queue_summaries:
            print("No review queues found in 'queues/'. Create one with 'aeb queue create'.")
            return 0
        print(f"Found {len(queue_summaries)} review queue(s):\n")
        print(f"{'QUEUE ID':<24} {'NAME':<28} {'ITEMS':<8} {'DONE':<8} {'FLAGGED':<8} {'FILE'}")
        print("-" * 100)
        for stat in queue_summaries:
            print(
                f"{stat['queue_id']:<24} {stat['name']:<28} {stat['total']:<8} "
                f"{stat['completed']:<8} {stat['flagged']:<8} {stat['file_path']}"
            )
        return 0

    if action == "export":
        if not args.queue_file:
            print("Error: queue_file is required for export", file=sys.stderr)
            return 1
        try:
            q = load_queue(args.queue_file)
            report = export_queue_report(q, flagged_only=bool(args.flagged_only))
            if args.output:
                out_p = Path(args.output)
                out_p.parent.mkdir(parents=True, exist_ok=True)
                out_p.write_text(report, encoding="utf-8")
                print(f"Exported review report to: {out_p}")
            else:
                print(report)
            return 0
        except Exception as exc:
            print(f"Error exporting queue report: {exc}", file=sys.stderr)
            return 1

    print("Unknown queue action. Use 'aeb queue --help' for options.", file=sys.stderr)
    return 1


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(prog="aeb", description="Ambient Expectation Benchmark CLI")
    sub = parser.add_subparsers(dest="command", required=True)

    p_val = sub.add_parser(
        "validate",
        help="Validate environment YAML/JSON files, directories, or stdin content",
    )
    p_val.add_argument(
        "target",
        nargs="?",
        default=None,
        help="Path to an environment file/directory, or '-' to read YAML/JSON from stdin",
    )
    p_val.add_argument(
        "--scenarios",
        default=None,
        help="File or directory of environments (alias for positional target; defaults to 'examples')",
    )
    p_val.add_argument(
        "--stdin",
        action="store_true",
        help="Read YAML/JSON environment content from stdin",
    )
    p_val.add_argument(
        "--json",
        action="store_true",
        help="Emit machine-readable JSON validation report",
    )
    p_val.add_argument(
        "--strict",
        action="store_true",
        help="Treat warnings as validation failures",
    )
    p_val.set_defaults(func=_cmd_validate)

    p_run = sub.add_parser("run", help="Run a model against environments and write results.json")
    p_run.add_argument("--scenarios", default="examples")
    p_run.add_argument(
        "--model",
        required=True,
        help="Config ID in configs/models.yaml or 'module:ClassOrFactory' path",
    )
    p_run.add_argument("--models-config", default="configs/models.yaml")
    p_run.add_argument(
        "--run-id",
        default=None,
        help="Run folder name under --out-dir (default: '<YYYYMMDD-HHMMSS>_<model>', UTC start time)",
    )
    p_run.add_argument("--out-dir", default="runs")
    p_run.add_argument("--seed", type=int, default=None)
    p_run.add_argument("--limit", type=int, default=None)
    p_run.add_argument("--workers", type=int, default=1)
    p_run.add_argument("--rpm", type=int, default=None)
    p_run.add_argument(
        "--resume",
        action="store_true",
        help="Skip scenarios already graded in the run; without --run-id, resumes the latest run for this model",
    )
    p_run.set_defaults(func=_cmd_run)

    p_schema = sub.add_parser("schema", help="Print generated JSON Schema for Environment")
    p_schema.set_defaults(func=_cmd_schema)

    p_review = sub.add_parser(
        "review",
        help="Launch the local interactive web UI for human benchmarking and scenario review",
    )
    p_review.add_argument(
        "--queue",
        default=None,
        help="Path or ID of a review queue JSON file to load (defaults to latest queue)",
    )
    p_review.add_argument("--port", type=int, default=8080, help="Local server port (default: 8080)")
    p_review.add_argument("--host", default="127.0.0.1", help="Local server host (default: 127.0.0.1)")
    p_review.add_argument(
        "--no-browser",
        action="store_true",
        help="Do not automatically open the browser on startup",
    )
    p_review.set_defaults(func=_cmd_review)

    p_queue = sub.add_parser("queue", help="Manage evaluation queues for human review")
    q_sub = p_queue.add_subparsers(dest="queue_action", required=True)

    q_create = q_sub.add_parser("create", help="Create a blinded, interleaved review queue from scenarios")
    q_create.add_argument("--scenarios", default="scenarios", help="Scenarios folder or file (default: 'scenarios')")
    q_create.add_argument("--output", default=None, help="Output JSON queue file path (defaults to 'queues/<id>.json')")
    q_create.add_argument("--name", default=None, help="Display name for the review queue")
    q_create.add_argument("--difficulty", type=int, choices=[1, 2, 3, 4], default=None, help="Filter by difficulty")
    q_create.add_argument("--limit", type=int, default=None, help="Maximum number of scenarios in queue")
    q_create.add_argument("--seed", type=int, default=None, help="Random seed for interleaving shuffle")
    q_create.set_defaults(func=_cmd_queue)

    q_list = q_sub.add_parser("list", help="List existing review queues and their progress")
    q_list.set_defaults(func=_cmd_queue)

    q_export = q_sub.add_parser("export", help="Export reviewer comments and feedback report for Antigravity agents")
    q_export.add_argument("queue_file", help="Path to review queue JSON file")
    q_export.add_argument("--flagged-only", action="store_true", help="Only include scenarios marked for review")
    q_export.add_argument("--output", default=None, help="Path to write Markdown report (defaults to stdout)")
    q_export.set_defaults(func=_cmd_queue)

    return parser


def main(argv: Optional[list[str]] = None) -> int:
    parser = build_parser()
    args = parser.parse_args(argv)
    return int(args.func(args))


if __name__ == "__main__":
    raise SystemExit(main())
