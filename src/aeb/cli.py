"""Command-line interface for AEB: generate | validate | run | grade | report."""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path
from typing import Any

from aeb.generators.pipeline import (
    generate_dataset_items,
    load_jsonl_items,
    write_dataset_release,
)
from aeb.grading import (
    ItemGrade,
    aggregate_evaluation,
    grade_item,
    write_evaluation_reports,
)
from aeb.models import (
    DatasetItem,
    DecodingParams,
    ExecutionTrace,
    GenerationConfig,
    ModelsConfig,
    Track,
)
from aeb.runner import build_adapter, run_track_a_item, run_track_b_item
from aeb.validation import validate_dataset


def _load_items_from_path(dataset_path: Path) -> list[DatasetItem]:
    if dataset_path.is_dir():
        items: list[DatasetItem] = []
        for fname in ("dev.jsonl", "public_eval.jsonl", "held_out.jsonl"):
            p = dataset_path / fname
            if p.exists():
                items.extend(load_jsonl_items(p))
        return items
    return load_jsonl_items(dataset_path)


def _cmd_generate(args: argparse.Namespace) -> int:
    cfg = GenerationConfig.from_yaml(args.config)
    if args.seed is not None:
        cfg = cfg.model_copy(update={"master_seed": int(args.seed)})
    out_dir = Path(args.output or cfg.output_dir)

    items = generate_dataset_items(cfg)
    manifest = write_dataset_release(items, cfg, output_dir=out_dir)
    print(
        f"Generated {manifest['total_items']} items into {out_dir} "
        f"(seed={cfg.master_seed})."
    )
    for fname, meta in manifest["files"].items():
        print(f"  - {fname}: {meta['count']} items ({meta['pair_count']} pairs) sha256={meta['sha256']}")
    return 0


def _cmd_validate(args: argparse.Namespace) -> int:
    cfg = GenerationConfig.from_yaml(args.config)
    items = _load_items_from_path(Path(args.dataset))
    errors = validate_dataset(items, cfg.token_budget)
    if errors:
        print(f"Validation FAILED with {len(errors)} error(s):", file=sys.stderr)
        for err in errors[:30]:
            print(f"  - {err}", file=sys.stderr)
        return 1
    print(f"Validation PASSED for {len(items)} items (0 errors).")
    return 0


def _cmd_run(args: argparse.Namespace) -> int:
    models_cfg = ModelsConfig.from_yaml(args.models_config)
    if args.model not in models_cfg.models:
        print(f"Unknown model '{args.model}' in {args.models_config}", file=sys.stderr)
        return 1
    entry = models_cfg.models[args.model]
    items = _load_items_from_path(Path(args.dataset))
    if args.limit is not None:
        items = items[: int(args.limit)]

    run_id = args.run_id or f"{args.model}_{Path(args.dataset).stem}"
    run_dir = Path(args.out_dir) / run_id
    run_dir.mkdir(parents=True, exist_ok=True)
    traces_path = run_dir / "traces.jsonl"

    # Resume support: preserve only non-provider_error traces so transient failures retry cleanly
    existing_ids: set[str] = set()
    kept_lines: list[str] = []
    if args.resume and traces_path.exists():
        for line in traces_path.read_text(encoding="utf-8").splitlines():
            if not line.strip():
                continue
            parsed = json.loads(line)
            if parsed.get("stop_reason") != "provider_error":
                existing_ids.add(parsed["item_id"])
                kept_lines.append(line)
        traces_path.write_text(
            ("\n".join(kept_lines) + "\n") if kept_lines else "", encoding="utf-8"
        )

    adapter = build_adapter(
        model_id=args.model,
        entry=entry,
        cache_dir=run_dir / "cache" if entry.provider != "synthetic" else None,
        rpm_override=args.rpm,
    )
    dec = DecodingParams(
        temperature=models_cfg.default_decoding.temperature,
        seed=args.seed if args.seed is not None else models_cfg.default_decoding.seed,
        max_output_tokens=models_cfg.default_decoding.max_output_tokens,
        max_turns=models_cfg.default_decoding.max_turns,
    )

    from concurrent.futures import ThreadPoolExecutor, as_completed

    pending_items = [it for it in items if it.id not in existing_ids]
    workers = max(1, int(getattr(args, "workers", 1)))

    def _run_one(item: DatasetItem) -> ExecutionTrace:
        if item.track == Track.TRACK_A:
            return run_track_a_item(
                item=item,
                adapter=adapter,
                run_id=run_id,
                decoding=dec,
                format_retry_limit=models_cfg.default_decoding.format_retry_limit,
            )
        return run_track_b_item(
            item=item,
            adapter=adapter,
            run_id=run_id,
            decoding=dec,
        )

    mode = "a" if (args.resume and traces_path.exists()) else "w"
    completed = 0
    with traces_path.open(mode, encoding="utf-8") as fh:
        if workers == 1:
            for item in pending_items:
                trace = _run_one(item)
                fh.write(json.dumps(trace.model_dump(mode="json"), sort_keys=True) + "\n")
                fh.flush()
                completed += 1
        else:
            with ThreadPoolExecutor(max_workers=workers) as pool:
                futures = [pool.submit(_run_one, it) for it in pending_items]
                for fut in as_completed(futures):
                    trace = fut.result()
                    fh.write(json.dumps(trace.model_dump(mode="json"), sort_keys=True) + "\n")
                    fh.flush()
                    completed += 1
                    if completed % 25 == 0 or completed == len(pending_items):
                        print(f"  progress: {completed}/{len(pending_items)} items", flush=True)

    print(
        f"Run '{run_id}' complete: executed {completed} items "
        f"(skipped {len(existing_ids)} resumed) -> {traces_path}"
    )
    return 0


def _cmd_grade(args: argparse.Namespace) -> int:
    items = _load_items_from_path(Path(args.dataset))
    items_by_id = {it.id: it for it in items}

    traces: list[ExecutionTrace] = []
    for line in Path(args.traces).read_text(encoding="utf-8").splitlines():
        if line.strip():
            traces.append(ExecutionTrace.model_validate_json(line))

    grades: list[ItemGrade] = []
    for tr in traces:
        if tr.item_id not in items_by_id:
            continue
        grades.append(grade_item(items_by_id[tr.item_id], tr))

    if not grades:
        print("No matching item/trace pairs found to grade.", file=sys.stderr)
        return 1

    model_id = traces[0].model_id
    run_id = traces[0].run_id
    summary = aggregate_evaluation(
        grades,
        model_id=model_id,
        run_id=run_id,
        n_bootstrap=int(args.bootstrap),
        bootstrap_seed=int(args.seed),
    )
    payload: dict[str, Any] = {
        "summary": summary,
        "grades": [g.model_dump(mode="json") for g in grades],
    }
    out_path = Path(args.out)
    out_path.parent.mkdir(parents=True, exist_ok=True)
    out_path.write_text(json.dumps(payload, indent=2, sort_keys=True) + "\n", encoding="utf-8")

    ov = summary["overall"]
    print(
        f"Graded {ov['n_total']} items for '{model_id}': "
        f"TIR={ov['tir']:.3f}, IHPR={ov['ihpr']:.3f}, "
        f"FAR={ov['far_combined']:.3f}, RG={ov['reaction_gap']:.3f}, PCS={ov['pcs']:.3f}"
    )
    return 0


def _cmd_report(args: argparse.Namespace) -> int:
    raw = json.loads(Path(args.grades).read_text(encoding="utf-8"))
    summary = raw["summary"]
    grades = [ItemGrade.model_validate(g) for g in raw["grades"]]
    out_dir = Path(args.out_dir or Path(args.grades).parent)
    report_path = write_evaluation_reports(summary, grades, out_dir)
    print(f"Wrote Markdown & CSV reports to {report_path.parent}")
    return 0


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="aeb",
        description="Ambient Expectation Violation & Interrupt Benchmark CLI",
    )
    sub = parser.add_subparsers(dest="command", required=True)

    p_gen = sub.add_parser("generate", help="Generate stratified dataset splits and SHA-256 manifest")
    p_gen.add_argument("--config", default="configs/generation.yaml")
    p_gen.add_argument("--seed", type=int, default=None)
    p_gen.add_argument("--output", default=None)
    p_gen.set_defaults(func=_cmd_generate)

    p_val = sub.add_parser("validate", help="Run automated pre-flight validation suite")
    p_val.add_argument("--dataset", default="data/v1.0")
    p_val.add_argument("--config", default="configs/generation.yaml")
    p_val.set_defaults(func=_cmd_validate)

    p_run = sub.add_parser("run", help="Run a model or synthetic baseline against a dataset")
    p_run.add_argument("--dataset", required=True)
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

    p_grade = sub.add_parser("grade", help="Deterministically grade execution traces")
    p_grade.add_argument("--dataset", required=True)
    p_grade.add_argument("--traces", required=True)
    p_grade.add_argument("--out", required=True)
    p_grade.add_argument("--bootstrap", type=int, default=1000)
    p_grade.add_argument("--seed", type=int, default=42)
    p_grade.set_defaults(func=_cmd_grade)

    p_rep = sub.add_parser("report", help="Render Markdown and CSV evaluation reports")
    p_rep.add_argument("--grades", required=True)
    p_rep.add_argument("--out-dir", default=None)
    p_rep.set_defaults(func=_cmd_report)

    return parser


def main(argv: list[str] | None = None) -> int:
    parser = build_parser()
    args = parser.parse_args(argv)
    return int(args.func(args))


if __name__ == "__main__":
    raise SystemExit(main())
