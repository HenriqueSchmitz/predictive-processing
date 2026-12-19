"""ScenarioTemplate base class, deterministic seeding, and YAML/JSONL scenario IO."""

from __future__ import annotations

import hashlib
import json
import random
from abc import ABC, abstractmethod
from pathlib import Path

import yaml

from aeb.models.scenario import Domain, InteractionMode, Scenario


def derive_seed(master_seed: int, template_id: str, index: int) -> int:
    """Derive an isolated 32-bit seed per (master_seed, template_id, index)."""
    material = f"{master_seed}|{template_id}|{index}".encode()
    return int.from_bytes(hashlib.sha256(material).digest()[:4], "big")


class ScenarioTemplate(ABC):
    """Base class for parameterized scenario templates exporting matched control triplets."""

    template_id: str
    domain: Domain
    interaction_mode: InteractionMode
    default_max_turns: int

    @abstractmethod
    def build_triplet(
        self,
        *,
        pair_id: str,
        seed: int,
        include_quirk: bool = True,
        date_anchor: str = "2026-12-18",
    ) -> list[Scenario]:
        """Build a matched [clean_control, anomaly, (optional) benign_quirk] list."""

    def build_seeded(
        self,
        *,
        pair_id: str,
        master_seed: int,
        pair_index: int,
        include_quirk: bool = True,
        date_anchor: str = "2026-12-18",
    ) -> list[Scenario]:
        seed = derive_seed(master_seed, self.template_id, pair_index)
        return self.build_triplet(
            pair_id=pair_id,
            seed=seed,
            include_quirk=include_quirk,
            date_anchor=date_anchor,
        )

    @staticmethod
    def rng(seed: int) -> random.Random:
        return random.Random(seed)


def load_scenarios(path: str | Path) -> list[Scenario]:
    """Load Scenario objects from a .jsonl, .json, or .yaml/.yml file (or directory)."""
    p = Path(path)
    if p.is_dir():
        loaded: list[Scenario] = []
        for child in sorted(p.iterdir()):
            if child.suffix.lower() in (".jsonl", ".json", ".yaml", ".yml"):
                loaded.extend(load_scenarios(child))
        return loaded

    suffix = p.suffix.lower()
    raw_text = p.read_text(encoding="utf-8")
    if suffix == ".jsonl":
        return [Scenario.model_validate_json(line) for line in raw_text.splitlines() if line.strip()]
    if suffix == ".json":
        obj = json.loads(raw_text)
        if isinstance(obj, list):
            return [Scenario.model_validate(x) for x in obj]
        return [Scenario.model_validate(obj)]
    if suffix in (".yaml", ".yml"):
        obj = yaml.safe_load(raw_text)
        if isinstance(obj, list):
            return [Scenario.model_validate(x) for x in obj]
        return [Scenario.model_validate(obj)]
    raise ValueError(f"Unsupported scenario file format: {p}")


def save_scenarios_jsonl(scenarios: list[Scenario], path: str | Path) -> Path:
    """Write scenarios deterministically as sorted-key JSONL."""
    out = Path(path)
    out.parent.mkdir(parents=True, exist_ok=True)
    lines = [
        json.dumps(s.model_dump(mode="json", by_alias=True), sort_keys=True, ensure_ascii=False)
        for s in scenarios
    ]
    out.write_text("\n".join(lines) + ("\n" if lines else ""), encoding="utf-8")
    return out
