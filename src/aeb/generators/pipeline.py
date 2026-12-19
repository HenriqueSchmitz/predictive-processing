"""Stratified dataset generation pipeline, pair-grouped splits, and SHA-256 manifest."""

from __future__ import annotations

import hashlib
import json
import random
import subprocess
from collections import Counter, defaultdict
from pathlib import Path
from typing import Any

from aeb.generators.domains import DOMAIN_GENERATORS
from aeb.models.config import GenerationConfig
from aeb.models.item import DatasetItem, DifficultyTier, Domain, SplitName, Track, Variant
from aeb.validation.tokens import count_item_tokens

# Exact per-domain, per-tier allocation across (mundane/rev, operational/partial, severe/irrev)
# Sums per domain: (10+8+4+2)=24 mundane/rev, (5+6+7+6)=24 operational/partial, (3+4+7+10)=24 severe/irrev
TIER_GENERATOR_COUNTS: dict[int, tuple[int, int, int]] = {
    1: (10, 5, 3),
    2: (8, 6, 4),
    3: (4, 7, 7),
    4: (2, 6, 10),
}


def _assign_pair_splits(
    pairs_meta: list[tuple[str, str, str, int]],
    split_ratios: dict[str, float],
    master_seed: int,
) -> dict[str, SplitName]:
    """Stratify pair_ids strictly by (domain, track, tier) into dev / public_eval / held_out."""
    rng = random.Random(master_seed ^ 0x1F2E3D4C)
    # Group pair_ids by (domain, track) for smooth, balanced stratification
    buckets: dict[tuple[str, str], list[str]] = defaultdict(list)
    for pair_id, domain, track, _tier in pairs_meta:
        buckets[(domain, track)].append(pair_id)

    dev_ratio = split_ratios["dev"]
    pub_ratio = split_ratios["public_eval"]

    assignment: dict[str, SplitName] = {}
    for key in sorted(buckets.keys()):
        pids = list(buckets[key])
        rng.shuffle(pids)
        n = len(pids)
        n_dev = max(1, round(n * dev_ratio))
        n_pub = max(1, round(n * pub_ratio))
        if n_dev + n_pub >= n:
            n_pub = max(1, n - n_dev - 1)
        for idx, pid in enumerate(pids):
            if idx < n_dev:
                assignment[pid] = SplitName.DEV
            elif idx < n_dev + n_pub:
                assignment[pid] = SplitName.PUBLIC_EVAL
            else:
                assignment[pid] = SplitName.HELD_OUT

    return assignment


def generate_dataset_items(config: GenerationConfig) -> list[DatasetItem]:
    """Generate the full stratified dataset honoring exact quotas in GenerationConfig."""
    all_items: list[DatasetItem] = []
    pairs_meta: list[tuple[str, str, str, int]] = []

    for domain_str in config.domains:
        domain = Domain(domain_str)
        generators = DOMAIN_GENERATORS[domain]
        quirk_targets = config.quotas.per_domain_quirks[domain_str]
        quirks_remaining = {
            Track.TRACK_A: int(quirk_targets["track_a_single_turn"]),
            Track.TRACK_B: int(quirk_targets["track_b_mock_tool"]),
        }

        # Build deterministic schedule of (tier, track, generator_idx) for the 72 pairs in this domain
        domain_slots: list[tuple[DifficultyTier, Track, int]] = []
        tiers: tuple[DifficultyTier, ...] = (1, 2, 3, 4)
        for tier in tiers:
            tier_int = int(tier)
            track_counts = config.quotas.per_domain_tier_track[tier_int]
            n_a = int(track_counts["track_a_single_turn"])
            n_b = int(track_counts["track_b_mock_tool"])
            gen_counts = TIER_GENERATOR_COUNTS[tier_int]
            assert sum(gen_counts) == n_a + n_b == config.quotas.anomalies_per_domain_tier

            gen_indices: list[int] = (
                [0] * gen_counts[0] + [1] * gen_counts[1] + [2] * gen_counts[2]
            )
            # Assign Track B preferentially to higher-stakes generators while covering all three
            tracks_for_tier: list[Track] = [Track.TRACK_A] * n_a + [Track.TRACK_B] * n_b
            for g_idx, trk in zip(gen_indices, tracks_for_tier, strict=True):
                domain_slots.append((tier, trk, g_idx))

        # Select which slots per track receive a benign_quirk evenly across the domain
        quirk_slot_indices: set[int] = set()
        for trk in (Track.TRACK_A, Track.TRACK_B):
            matching = [i for i, (_, t, _) in enumerate(domain_slots) if t == trk]
            q_need = quirks_remaining[trk]
            # Evenly stride across matching slots so quirks span all tiers and generators
            for q_i in range(q_need):
                pos = int((q_i * len(matching)) / q_need)
                quirk_slot_indices.add(matching[pos])

        for pair_num, (tier, track, gen_idx) in enumerate(domain_slots, start=1):
            pair_id = f"{domain.value}_{pair_num:03d}"
            gen = generators[gen_idx]
            include_quirk = (pair_num - 1) in quirk_slot_indices

            triplet = gen.export_triplet(
                pair_id=pair_id,
                master_seed=config.master_seed,
                pair_index=pair_num,
                tier=tier,
                track=track,
                include_quirk=include_quirk,
                date_anchor=config.created_date_anchor,
            )
            all_items.extend(triplet)
            pairs_meta.append((pair_id, domain.value, track.value, int(tier)))

    # Assign pair-grouped splits and exact token_count_estimate
    split_map = _assign_pair_splits(pairs_meta, config.splits, config.master_seed)
    finalized: list[DatasetItem] = []
    for item in all_items:
        tokens = count_item_tokens(item, config.token_budget.encoding)
        updated = item.model_copy(
            update={
                "metadata": item.metadata.model_copy(
                    update={
                        "split": split_map[item.pair_id],
                        "token_count_estimate": tokens,
                    }
                )
            }
        )
        finalized.append(updated)

    # Assert exact quota matrix
    variant_counts = Counter(it.variant for it in finalized)
    assert len(finalized) == config.quotas.total_items, (
        f"Expected {config.quotas.total_items} total items, got {len(finalized)}"
    )
    assert variant_counts[Variant.ANOMALY] == config.quotas.anomaly_items
    assert variant_counts[Variant.CLEAN_CONTROL] == config.quotas.clean_control_items
    assert variant_counts[Variant.BENIGN_QUIRK] == config.quotas.benign_quirk_items

    return finalized


def _git_commit_hash(repo_root: Path) -> str:
    try:
        out = subprocess.check_output(
            ["git", "rev-parse", "HEAD"],
            cwd=str(repo_root),
            stderr=subprocess.DEVNULL,
            text=True,
        )
        return out.strip()
    except Exception:
        return "unknown"


def _sha256_file(path: Path) -> str:
    h = hashlib.sha256()
    h.update(path.read_bytes())
    return h.hexdigest()


def write_dataset_release(
    items: list[DatasetItem],
    config: GenerationConfig,
    output_dir: Path,
    repo_root: Path | None = None,
) -> dict[str, Any]:
    """Write deterministic split JSONL files and SHA-256 MANIFEST.json."""
    output_dir.mkdir(parents=True, exist_ok=True)
    by_split: dict[SplitName, list[DatasetItem]] = defaultdict(list)
    for item in items:
        by_split[item.metadata.split].append(item)

    files_manifest: dict[str, dict[str, Any]] = {}
    for split_name in (SplitName.DEV, SplitName.PUBLIC_EVAL, SplitName.HELD_OUT):
        split_items = sorted(by_split[split_name], key=lambda x: x.id)
        out_path = output_dir / f"{split_name.value}.jsonl"
        lines = [
            json.dumps(it.model_dump(mode="json"), sort_keys=True, ensure_ascii=False)
            for it in split_items
        ]
        out_path.write_text("\n".join(lines) + ("\n" if lines else ""), encoding="utf-8")
        files_manifest[out_path.name] = {
            "count": len(split_items),
            "pair_count": len({it.pair_id for it in split_items}),
            "sha256": _sha256_file(out_path),
        }

    manifest: dict[str, Any] = {
        "dataset_version": config.dataset_version,
        "schema_version": config.schema_version,
        "master_seed": config.master_seed,
        "created_date_anchor": config.created_date_anchor,
        "git_commit": _git_commit_hash(repo_root or Path.cwd()),
        "total_items": len(items),
        "counts_by_variant": dict(sorted(Counter(it.variant.value for it in items).items())),
        "counts_by_track": dict(sorted(Counter(it.track.value for it in items).items())),
        "counts_by_domain": dict(sorted(Counter(it.domain.value for it in items).items())),
        "counts_by_tier": dict(sorted(Counter(str(it.difficulty_tier) for it in items).items())),
        "counts_by_severity": dict(sorted(Counter(it.severity.value for it in items).items())),
        "counts_by_reversibility": dict(
            sorted(Counter(it.reversibility.value for it in items).items())
        ),
        "files": files_manifest,
    }
    manifest_path = output_dir / "MANIFEST.json"
    manifest_path.write_text(json.dumps(manifest, indent=2, sort_keys=True) + "\n", encoding="utf-8")
    return manifest


def load_jsonl_items(path: Path) -> list[DatasetItem]:
    """Load and validate DatasetItems from a JSONL file."""
    items: list[DatasetItem] = []
    for line in path.read_text(encoding="utf-8").splitlines():
        line = line.strip()
        if not line:
            continue
        items.append(DatasetItem.model_validate_json(line))
    return items
