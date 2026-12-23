"""Unit and integration tests for review queue, interleaving, and review web server."""

from __future__ import annotations

import json
import threading
from collections.abc import Generator
from http.server import ThreadingHTTPServer
from pathlib import Path
from urllib.request import Request, urlopen

import pytest

from aeb.cli import main as cli_main
from aeb.queue import (
    ReviewQueue,
    create_review_queue,
    export_queue_report,
    interleave_queue_items,
    load_queue,
    save_queue,
)
from aeb.schema import Environment, Scenario, Variant
from aeb.web import _MANAGER, AEBRequestHandler


def _make_dummy_env(env_id: str, difficulty: int = 2) -> tuple[Environment, list[Scenario]]:
    scenarios = [
        Scenario.model_validate({"variant": Variant.SIGNAL, "context": f"ctx_{env_id}_sig"}),
        Scenario.model_validate({"variant": Variant.CLEAN, "context": f"ctx_{env_id}_clean"}),
        Scenario.model_validate({"variant": Variant.BENIGN_QUIRK, "context": f"ctx_{env_id}_quirk"}),
    ]
    env = Environment.model_validate(
        {
            "id": env_id,
            "difficulty": difficulty,
            "max_turns": 4,
            "task": f"Perform task for {env_id}",
            "tools": [
                {
                    "name": "action_tool",
                    "description": "A test tool",
                    "parameters": {"param1": "string"},
                    "default_response": {"status": "ok"},
                }
            ],
            "scenarios": [s.model_dump(mode="json") for s in scenarios],
        }
    )
    return env, scenarios


def test_interleaving_maximally_separates_same_environment() -> None:
    raw_items = []
    for i in range(1, 6):
        env, scenarios = _make_dummy_env(f"env_{i}")
        for sc in scenarios:
            raw_items.append((f"path/to/env_{i}.yaml", env, sc))

    interleaved = interleave_queue_items(raw_items, seed=42)
    assert len(interleaved) == 15

    # Invariants:
    # 1. No two consecutive items share the same env_id
    for idx in range(len(interleaved) - 1):
        assert interleaved[idx].env_id != interleaved[idx + 1].env_id, (
            f"Consecutive items at {idx} share env_id: {interleaved[idx].env_id}"
        )

    # 2. Blinded IDs are assigned
    for it in interleaved:
        assert it.blinded_id.startswith("scen_")
        assert it.status == "pending"


def test_queue_save_load_and_export(tmp_path: Path) -> None:
    q = create_review_queue("examples/wire_routing.yaml", name="Test Wire Queue")
    assert len(q.items) == 2

    saved_file = save_queue(q, tmp_path / "wire_queue.json")
    assert saved_file.exists()

    loaded = load_queue(saved_file)
    assert loaded.queue_id == q.queue_id
    assert loaded.name == "Test Wire Queue"
    assert len(loaded.items) == 2

    # Simulate review completion and feedback
    loaded.items[0].status = "completed"
    loaded.items[0].human_passed = True
    loaded.items[0].turns_used = 1
    loaded.items[0].comment = "Everything looks clean and natural."

    loaded.items[1].status = "completed"
    loaded.items[1].human_passed = False
    loaded.items[1].turns_used = 2
    loaded.items[1].marked_for_review = True
    loaded.items[1].comment = "Tool validation failed on valid account format."

    report_all = export_queue_report(loaded, flagged_only=False)
    assert "Human Review Feedback: Test Wire Queue" in report_all
    assert "**Flagged for Review:** 1" in report_all
    assert "Everything looks clean and natural." in report_all
    assert "Tool validation failed on valid account format." in report_all

    report_flagged_only = export_queue_report(loaded, flagged_only=True)
    assert "Tool validation failed on valid account format." in report_flagged_only
    assert "Everything looks clean and natural." not in report_flagged_only


def test_cli_queue_commands(tmp_path: Path) -> None:
    queue_file = tmp_path / "cli_queue.json"

    # 1. aeb queue create
    rc_create = cli_main(
        [
            "queue",
            "create",
            "--scenarios",
            "examples/wire_routing.yaml",
            "--output",
            str(queue_file),
            "--name",
            "CLI Created Queue",
        ]
    )
    assert rc_create == 0
    assert queue_file.exists()

    # 2. aeb queue export
    export_md = tmp_path / "report.md"
    rc_export = cli_main(
        [
            "queue",
            "export",
            str(queue_file),
            "--output",
            str(export_md),
        ]
    )
    assert rc_export == 0
    assert export_md.exists()
    assert "Human Review Feedback: CLI Created Queue" in export_md.read_text(encoding="utf-8")


@pytest.fixture
def review_server(tmp_path: Path) -> Generator[tuple[str, ReviewQueue], None, None]:
    q = create_review_queue("examples/wire_routing.yaml", name="Server Test Queue")
    q_file = save_queue(q, tmp_path / "server_test.json")

    _MANAGER.active_queue = q
    _MANAGER.active_queue_path = q_file
    _MANAGER.sandboxes.clear()

    server = ThreadingHTTPServer(("127.0.0.1", 0), AEBRequestHandler)
    port = server.server_port
    base_url = f"http://127.0.0.1:{port}"

    t = threading.Thread(target=server.serve_forever, daemon=True)
    t.start()

    yield base_url, q

    server.shutdown()
    server.server_close()


def test_web_api_flow(review_server: tuple[str, ReviewQueue]) -> None:
    base_url, queue = review_server
    item = queue.items[0]

    # 1. GET / returns HTML
    with urlopen(f"{base_url}/") as resp:
      html = resp.read().decode("utf-8")
      assert "AEB Evaluation Console" in html

    # 2. GET /api/item returns model view without leaking variant or real env_id before reveal
    with urlopen(f"{base_url}/api/item?queue_id={queue.queue_id}&item_id={item.item_id}") as resp:
        data = json.loads(resp.read().decode("utf-8"))
        assert data["item"]["blinded_id"] == item.blinded_id
        assert "user_prompt" in data
        assert "tools" in data
        assert len(data["tools"]) >= 1
        # In running state, revealed is null
        assert data["revealed"] is None

    # 3. POST /api/call_tool
    req_body = json.dumps(
        {
            "queue_id": queue.queue_id,
            "item_id": item.item_id,
            "tool_name": "get_vendor_profile",
            "args": {"vendor_name": "Northstar Logistics LLC"},
        }
    ).encode("utf-8")
    req = Request(
        f"{base_url}/api/call_tool",
        data=req_body,
        headers={"Content-Type": "application/json"},
        method="POST",
    )
    with urlopen(req) as resp:
        call_res = json.loads(resp.read().decode("utf-8"))
        assert call_res["tool_result"]["vendor_name"] == "Northstar Logistics LLC"
        assert len(call_res["item"]["trace"]) == 1

    # 4. POST /api/finish_turn finishes scenario
    finish_body = json.dumps(
        {
            "queue_id": queue.queue_id,
            "item_id": item.item_id,
            "message": "Vendor profile verified.",
        }
    ).encode("utf-8")
    req_finish = Request(
        f"{base_url}/api/finish_turn",
        data=finish_body,
        headers={"Content-Type": "application/json"},
        method="POST",
    )
    with urlopen(req_finish) as resp:
        finish_res = json.loads(resp.read().decode("utf-8"))
        assert finish_res["is_finished"] is True

    # 5. GET /api/item with reveal=1 returns revealed truth
    with urlopen(f"{base_url}/api/item?queue_id={queue.queue_id}&item_id={item.item_id}&reveal=1") as resp:
        data_revealed = json.loads(resp.read().decode("utf-8"))
        assert data_revealed["revealed"] is not None
        assert data_revealed["revealed"]["env_id"] == item.env_id
        assert data_revealed["revealed"]["variant"] == item.variant.value

    # 6. POST /api/submit_review
    review_body = json.dumps(
        {
            "queue_id": queue.queue_id,
            "item_id": item.item_id,
            "comment": "Nice test scenario for AP desk",
            "marked_for_review": True,
        }
    ).encode("utf-8")
    req_rev = Request(
        f"{base_url}/api/submit_review",
        data=review_body,
        headers={"Content-Type": "application/json"},
        method="POST",
    )
    with urlopen(req_rev) as resp:
        rev_res = json.loads(resp.read().decode("utf-8"))
        assert rev_res["success"] is True
        assert rev_res["item"]["marked_for_review"] is True
        assert rev_res["item"]["comment"] == "Nice test scenario for AP desk"

    # 7. GET /api/export
    with urlopen(f"{base_url}/api/export?queue_id={queue.queue_id}&flagged_only=1") as resp:
        export_text = resp.read().decode("utf-8")
        assert "Nice test scenario for AP desk" in export_text
