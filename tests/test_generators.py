"""Tests for all 27 domain generators and deterministic seeding."""

from __future__ import annotations

from pathlib import Path

from aeb.generators import DOMAIN_GENERATORS, all_generators
from aeb.generators.pipeline import generate_dataset_items
from aeb.models import Domain, GenerationConfig, Track, Variant


def test_all_nine_domains_have_three_generators() -> None:
    assert len(DOMAIN_GENERATORS) == 9
    for domain in Domain:
        assert domain in DOMAIN_GENERATORS
        assert len(DOMAIN_GENERATORS[domain]) == 3
    assert len(all_generators()) == 27


def test_every_generator_produces_valid_triplets_both_tracks() -> None:
    for idx, gen in enumerate(all_generators(), start=1):
        for track in (Track.TRACK_A, Track.TRACK_B):
            triplet = gen.export_triplet(
                pair_id=f"{gen.domain.value}_test_{idx:02d}_{track.value}",
                master_seed=123456,
                pair_index=idx,
                tier=2,
                track=track,
                include_quirk=True,
            )
            assert len(triplet) == 3
            variants = {item.variant for item in triplet}
            assert variants == {Variant.CLEAN_CONTROL, Variant.ANOMALY, Variant.BENIGN_QUIRK}


def test_generation_reproducibility_and_quotas() -> None:
    repo_root = Path(__file__).resolve().parents[1]
    cfg = GenerationConfig.from_yaml(repo_root / "configs" / "generation.yaml")
    items_a = generate_dataset_items(cfg)
    items_b = generate_dataset_items(cfg)

    assert len(items_a) == 1500
    assert [it.model_dump(mode="json") for it in items_a] == [
        it.model_dump(mode="json") for it in items_b
    ]
