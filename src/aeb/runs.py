"""Run directory layout: run keys, execution log location, and per-difficulty trace paths.

Layout::

    runs/<run_key>/
    ├── results.json
    └── logs/
        ├── execution.log
        ├── difficulty_1/<scenario_id>.json
        ├── ...
        └── difficulty_4/<scenario_id>.json

``run_key`` defaults to ``<YYYYMMDD-HHMMSS>_<model>`` (UTC start time + model name), which keeps
runs from mixing and sorts chronologically.
"""

from __future__ import annotations

import re
from datetime import UTC, datetime
from pathlib import Path
from typing import Optional

from aeb.grading import ScenarioGrade

EXECUTION_LOG_NAME = "execution.log"
RUN_TIMESTAMP_FORMAT = "%Y%m%d-%H%M%S"
_RUN_KEY_RE = re.compile(r"^(\d{8}-\d{6})_(.+)$")


def model_slug(model_name: str) -> str:
    """Filesystem-safe model name (keeps letters, digits, '.', '_', '-')."""
    slug = re.sub(r"[^A-Za-z0-9._-]+", "-", model_name).strip("-")
    return slug or "model"


def make_run_key(model_name: str, started_at: Optional[datetime] = None) -> str:
    """Build a run key from the (UTC) start time and model name."""
    ts = (started_at or datetime.now(UTC)).astimezone(UTC)
    return f"{ts.strftime(RUN_TIMESTAMP_FORMAT)}_{model_slug(model_name)}"


def latest_run_key(out_dir: Path, model_name: str) -> Optional[str]:
    """Most recent run key in ``out_dir`` for ``model_name`` that has results, if any."""
    if not out_dir.is_dir():
        return None
    slug = model_slug(model_name)
    candidates = [
        p.name
        for p in out_dir.iterdir()
        if p.is_dir()
        and (p / "results.json").exists()
        and (m := _RUN_KEY_RE.match(p.name)) is not None
        and m.group(2) == slug
    ]
    return max(candidates) if candidates else None


def trace_path_for(log_dir: Path, grade: ScenarioGrade) -> Path:
    """Per-scenario trace path, grouped by difficulty level."""
    return log_dir / f"difficulty_{grade.difficulty}" / f"{grade.scenario_id}.json"
