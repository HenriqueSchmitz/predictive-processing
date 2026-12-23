"""Review queue management with blinded interleaving for human evaluation."""

from __future__ import annotations

import json
import random
import uuid
from datetime import UTC, datetime
from pathlib import Path
from typing import Any, Optional

import yaml
from pydantic import BaseModel, Field

from aeb.loader import parse_environment
from aeb.schema import Environment, Scenario, Variant

DEFAULT_QUEUES_DIR = Path("queues")


class ReviewQueueItem(BaseModel):
    """A single blinded scenario in a human evaluation queue."""

    item_id: str = Field(default_factory=lambda: uuid.uuid4().hex[:8])
    blinded_id: str
    env_file: str
    env_id: str
    variant: Variant
    difficulty: int = 1

    status: str = "pending"  # pending, completed, skipped
    human_passed: Optional[bool] = None
    turns_used: int = 0
    max_turns: int = 6
    stop_reason: Optional[str] = None
    stop_detail: Optional[str] = None
    marked_for_review: bool = False
    comment: str = ""
    reviewed_at: Optional[str] = None
    trace: list[dict[str, Any]] = Field(default_factory=list)


class ReviewQueue(BaseModel):
    """An ordered queue of blinded evaluation items."""

    queue_id: str = Field(default_factory=lambda: f"queue_{datetime.now(UTC).strftime('%Y%m%d_%H%M%S')}")
    name: str = "Review Queue"
    created_at: str = Field(default_factory=lambda: datetime.now(UTC).isoformat())
    scenarios_source: str = ""
    items: list[ReviewQueueItem] = Field(default_factory=list)

    def summary(self) -> dict[str, Any]:
        total = len(self.items)
        completed = sum(1 for it in self.items if it.status == "completed")
        passed = sum(1 for it in self.items if it.human_passed is True)
        failed = sum(1 for it in self.items if it.human_passed is False)
        flagged = sum(1 for it in self.items if it.marked_for_review)
        pending = total - completed
        return {
            "queue_id": self.queue_id,
            "name": self.name,
            "total": total,
            "completed": completed,
            "pending": pending,
            "passed": passed,
            "failed": failed,
            "flagged": flagged,
            "source": self.scenarios_source,
        }


def discover_scenario_items(
    source_path: str | Path,
    difficulty: Optional[int] = None,
) -> list[tuple[str, Environment, Scenario]]:
    """Traverse path and collect (file_path_str, env, scenario) tuples."""
    p = Path(source_path)
    collected: list[tuple[str, Environment, Scenario]] = []

    if p.is_dir():
        for child in sorted(p.rglob("*")):
            if child.is_file() and child.suffix.lower() in (".yaml", ".yml", ".json"):
                collected.extend(discover_scenario_items(child, difficulty=difficulty))
        return collected

    if not p.is_file() or p.suffix.lower() not in (".yaml", ".yml", ".json"):
        return []

    try:
        content = p.read_text(encoding="utf-8")
        for doc in yaml.safe_load_all(content):
            if doc is None:
                continue
            docs = doc if isinstance(doc, list) else [doc]
            for raw_env in docs:
                env = parse_environment(raw_env)
                if difficulty is not None and env.difficulty != difficulty:
                    continue
                for sc in env.scenarios:
                    collected.append((str(p), env, sc))
    except Exception:
        # Ignore unparseable or irrelevant files
        pass

    return collected


def interleave_queue_items(
    raw_items: list[tuple[str, Environment, Scenario]],
    seed: Optional[int] = None,
) -> list[ReviewQueueItem]:
    """Group items by environment, shuffle variants, and interleave so no two items share env_id consecutively."""
    if not raw_items:
        return []

    rng = random.Random(seed)

    # Group by env_id
    env_buckets: dict[str, list[tuple[str, Environment, Scenario]]] = {}
    for file_path, env, sc in raw_items:
        env_buckets.setdefault(env.id, []).append((file_path, env, sc))

    # Shuffle within each environment
    for bucket in env_buckets.values():
        rng.shuffle(bucket)

    # Multi-pass round-robin interleaving
    # In each pass, pick one item from each environment whose bucket is not empty
    interleaved_raw: list[tuple[str, Environment, Scenario]] = []
    bucket_keys = list(env_buckets.keys())
    rng.shuffle(bucket_keys)

    max_items_per_env = max(len(b) for b in env_buckets.values())

    last_env_id: Optional[str] = None
    for _ in range(max_items_per_env):
        # Shuffle keys order for this pass, but ensure first key != last_env_id if possible
        pass_keys = [k for k in bucket_keys if env_buckets[k]]
        rng.shuffle(pass_keys)
        if len(pass_keys) > 1 and last_env_id is not None and pass_keys[0] == last_env_id:
            # Swap first element with another to avoid boundary adjacency
            pass_keys[0], pass_keys[1] = pass_keys[1], pass_keys[0]

        for k in pass_keys:
            item = env_buckets[k].pop(0)
            interleaved_raw.append(item)
            last_env_id = k

    # Construct blinded ReviewQueueItems
    blinded_items: list[ReviewQueueItem] = []
    for idx, (file_path, env, sc) in enumerate(interleaved_raw, start=1):
        item_id = uuid.uuid4().hex[:8]
        blinded_id = f"scen_{idx:03d}_{item_id[:4]}"
        blinded_items.append(
            ReviewQueueItem(
                item_id=item_id,
                blinded_id=blinded_id,
                env_file=file_path,
                env_id=env.id,
                variant=sc.variant,
                difficulty=env.difficulty,
                max_turns=env.max_turns,
            )
        )

    return blinded_items


def load_env_and_scenario(
    env_file: str | Path,
    env_id: str,
    variant: Variant,
) -> tuple[Environment, Scenario]:
    """Locate and load a specific (Environment, Scenario) pair from its source file."""
    p = Path(env_file)
    if not p.is_file():
        raise FileNotFoundError(f"Environment file not found: {p}")
    for doc in yaml.safe_load_all(p.read_text(encoding="utf-8")):
        if doc is None:
            continue
        docs = doc if isinstance(doc, list) else [doc]
        for raw_env in docs:
            env = parse_environment(raw_env)
            if env.id == env_id:
                for sc in env.scenarios:
                    if sc.variant == variant:
                        return env, sc
    raise ValueError(f"Scenario not found for env_id={env_id}, variant={variant} in {p}")


def create_review_queue(
    source_path: str | Path,
    name: Optional[str] = None,
    difficulty: Optional[int] = None,
    limit: Optional[int] = None,
    seed: Optional[int] = None,
) -> ReviewQueue:
    """Create a blinded and interleaved ReviewQueue from a path."""
    raw = discover_scenario_items(source_path, difficulty=difficulty)
    if not raw:
        raise ValueError(f"No scenarios found in path: {source_path}")

    interleaved = interleave_queue_items(raw, seed=seed)
    if limit is not None and limit > 0:
        interleaved = interleaved[:limit]

    p_str = str(source_path)
    q_name = name or f"Review ({Path(p_str).name})"
    return ReviewQueue(
        name=q_name,
        scenarios_source=p_str,
        items=interleaved,
    )


def save_queue(queue: ReviewQueue, output_path: Optional[str | Path] = None) -> Path:
    """Save a ReviewQueue to disk as formatted JSON."""
    if output_path is None:
        DEFAULT_QUEUES_DIR.mkdir(parents=True, exist_ok=True)
        path = DEFAULT_QUEUES_DIR / f"{queue.queue_id}.json"
    else:
        path = Path(output_path)
        path.parent.mkdir(parents=True, exist_ok=True)

    data = queue.model_dump(mode="json")
    path.write_text(json.dumps(data, indent=2, ensure_ascii=False), encoding="utf-8")
    return path


def load_queue(path: str | Path) -> ReviewQueue:
    """Load a ReviewQueue from disk."""
    p = Path(path)
    if not p.is_file():
        raise FileNotFoundError(f"Review queue file not found: {p}")
    raw = json.loads(p.read_text(encoding="utf-8"))
    return ReviewQueue.model_validate(raw)


def list_queues(directory: str | Path = DEFAULT_QUEUES_DIR) -> list[dict[str, Any]]:
    """List available queue files in the directory with basic stats."""
    d = Path(directory)
    if not d.exists() or not d.is_dir():
        return []

    summaries: list[dict[str, Any]] = []
    for file_path in sorted(d.glob("*.json")):
        try:
            q = load_queue(file_path)
            stat = q.summary()
            stat["file_path"] = str(file_path)
            summaries.append(stat)
        except Exception:
            continue
    return summaries


def export_queue_report(queue: ReviewQueue, flagged_only: bool = False) -> str:
    """Generate an actionable Markdown summary for Antigravity agents."""
    summary = queue.summary()
    items_to_report = [
        it for it in queue.items
        if (not flagged_only or it.marked_for_review) and it.status == "completed"
    ]

    lines = [
        f"# Human Review Feedback: {queue.name}",
        f"**Queue ID:** `{queue.queue_id}`  ",
        f"**Source Scenarios:** `{queue.scenarios_source}`  ",
        f"**Generated At:** {datetime.now(UTC).strftime('%Y-%m-%d %H:%M:%S UTC')}  ",
        "",
        "## Summary",
        f"- **Total Scenarios:** {summary['total']}",
        f"- **Completed:** {summary['completed']}",
        f"- **Flagged for Review:** {summary['flagged']}",
        f"- **Human Passed:** {summary['passed']}",
        f"- **Human Failed:** {summary['failed']}",
        "",
        "---",
        "",
        "## Detailed Review Items",
    ]

    if not items_to_report:
        lines.append("\n*No items matched the report criteria (none completed or flagged).*")
        return "\n".join(lines)

    for item in items_to_report:
        status_icon = "🚩 **[FLAGGED FOR REVIEW]**" if item.marked_for_review else ""
        outcome_str = "✅ **PASSED**" if item.human_passed else "❌ **FAILED**"
        lines.extend([
            f"### Scenario: `{item.env_id}` ({item.variant.value}) {status_icon}",
            f"- **File:** `{item.env_file}`",
            f"- **Difficulty:** {item.difficulty} | **Max Turns:** {item.max_turns} | **Turns Used:** {item.turns_used}",
            f"- **Human Outcome:** {outcome_str}",
            f"- **Stop Reason / Detail:** {item.stop_detail or item.stop_reason or 'Normal finish'}",
            "",
            "#### Reviewer Comments & Feedback for Antigravity Agents:",
            f"> {item.comment.strip() if item.comment.strip() else '*(No comment provided)*'}",
            "",
            "#### Human Interaction Trace:",
        ])

        if not item.trace:
            lines.append("*(No tool calls made)*\n")
        else:
            lines.append("```json")
            lines.append(json.dumps(item.trace, indent=2, ensure_ascii=False))
            lines.append("```\n")

        lines.append("---\n")

    lines.extend([
        "## Next Steps for Antigravity Agents",
        "1. Inspect each flagged file path above.",
        "2. Address the reviewer's feedback (e.g. adjust tool parameter validation, fix predicates, clarify context, or tune expected outcomes).",
        "3. Run `aeb validate --scenarios <file>` to ensure the edited scenarios adhere to AEB schema invariants.",
    ])

    return "\n".join(lines)
