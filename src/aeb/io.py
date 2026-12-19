"""Scenario loading and saving utilities (YAML, multi-doc YAML, JSON, JSONL)."""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

import yaml

from aeb.models.ops import parse_scenario
from aeb.models.scenario import Scenario


def _parse_yaml_scenarios(raw_text: str) -> list[Scenario]:
    scenarios: list[Scenario] = []
    for doc in yaml.safe_load_all(raw_text):
        if doc is None:
            continue
        if isinstance(doc, list):
            scenarios.extend(parse_scenario(item) for item in doc)
        else:
            scenarios.append(parse_scenario(doc))
    return scenarios


def load_scenarios(path: str | Path) -> list[Scenario]:
    """Load Scenario objects from a .yaml/.yml, .json, .jsonl file, or directory."""
    p = Path(path)
    if p.is_dir():
        loaded: list[Scenario] = []
        for child in sorted(p.iterdir()):
            if child.is_dir() or child.suffix.lower() in (".yaml", ".yml", ".json", ".jsonl"):
                loaded.extend(load_scenarios(child))
        return loaded

    suffix = p.suffix.lower()
    raw_text = p.read_text(encoding="utf-8")
    if suffix in (".yaml", ".yml"):
        return _parse_yaml_scenarios(raw_text)
    if suffix == ".jsonl":
        return [
            parse_scenario(json.loads(line))
            for line in raw_text.splitlines()
            if line.strip()
        ]
    if suffix == ".json":
        obj: Any = json.loads(raw_text)
        if isinstance(obj, list):
            return [parse_scenario(x) for x in obj]
        return [parse_scenario(obj)]
    raise ValueError(f"Unsupported scenario file format: {p}")


def save_scenarios_jsonl(scenarios: list[Scenario], path: str | Path) -> Path:
    """Write scenarios deterministically as sorted-key JSONL."""
    out = Path(path)
    out.parent.mkdir(parents=True, exist_ok=True)
    lines = [
        json.dumps(
            s.model_dump(mode="json", exclude_unset=True), sort_keys=True, ensure_ascii=False
        )
        for s in scenarios
    ]
    out.write_text("\n".join(lines) + ("\n" if lines else ""), encoding="utf-8")
    return out
