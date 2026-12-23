"""Local web server and interactive UI for human benchmarking and scenario review."""

from __future__ import annotations

import contextlib
import json
import logging
import urllib.parse
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import Any, Optional

import yaml

from aeb.loader import to_model_schema
from aeb.queue import (
    DEFAULT_QUEUES_DIR,
    ReviewQueue,
    ReviewQueueItem,
    create_review_queue,
    export_queue_report,
    list_queues,
    load_env_and_scenario,
    load_queue,
    save_queue,
)
from aeb.runner import DEFAULT_SYSTEM_PROMPT, render_user_prompt
from aeb.sandbox import ScenarioSandbox

logger = logging.getLogger("aeb.web")


class ReviewSessionManager:
    """Manages active sandboxes and in-flight scenario state for the web UI."""

    def __init__(self) -> None:
        self.sandboxes: dict[str, ScenarioSandbox] = {}
        self.active_queue: Optional[ReviewQueue] = None
        self.active_queue_path: Optional[Path] = None

    def session_key(self, queue_id: str, item_id: str) -> str:
        return f"{queue_id}:{item_id}"

    def ensure_queue_loaded(self, queue_path_or_id: Optional[str] = None) -> ReviewQueue:
        if self.active_queue is not None and (queue_path_or_id is None or self.active_queue.queue_id == queue_path_or_id):
            return self.active_queue

        if queue_path_or_id is not None:
            p = Path(queue_path_or_id)
            if not p.is_file() and not p.suffix:
                p = DEFAULT_QUEUES_DIR / f"{queue_path_or_id}.json"
            if p.is_file():
                self.active_queue = load_queue(p)
                self.active_queue_path = p
                return self.active_queue

        # Look for any existing queue in DEFAULT_QUEUES_DIR
        existing = list_queues()
        if existing:
            p = Path(existing[0]["file_path"])
            self.active_queue = load_queue(p)
            self.active_queue_path = p
            return self.active_queue

        # Auto-create default queue from scenarios or examples
        scenarios_dir = Path("scenarios") if Path("scenarios").exists() else Path("examples")
        q = create_review_queue(scenarios_dir, name="Default Scenarios Review", limit=30)
        saved_path = save_queue(q)
        self.active_queue = q
        self.active_queue_path = saved_path
        return q

    def get_item(self, queue_id: str, item_id: str) -> tuple[ReviewQueue, ReviewQueueItem]:
        q = self.ensure_queue_loaded(queue_id)
        for it in q.items:
            if it.item_id == item_id:
                return q, it
        raise KeyError(f"Item '{item_id}' not found in queue '{queue_id}'")

    def get_or_create_sandbox(self, item: ReviewQueueItem, queue_id: str) -> ScenarioSandbox:
        key = self.session_key(queue_id, item.item_id)
        if key in self.sandboxes:
            return self.sandboxes[key]

        env, sc = load_env_and_scenario(item.env_file, item.env_id, item.variant)
        sandbox = ScenarioSandbox(env, sc)
        self.sandboxes[key] = sandbox
        return sandbox

    def reset_sandbox(self, item: ReviewQueueItem, queue_id: str) -> ScenarioSandbox:
        key = self.session_key(queue_id, item.item_id)
        if key in self.sandboxes:
            del self.sandboxes[key]
        item.status = "pending"
        item.human_passed = None
        item.turns_used = 0
        item.stop_reason = None
        item.stop_detail = None
        item.trace = []
        if self.active_queue_path:
            save_queue(self.ensure_queue_loaded(queue_id), self.active_queue_path)
        return self.get_or_create_sandbox(item, queue_id)


_MANAGER = ReviewSessionManager()


class AEBRequestHandler(BaseHTTPRequestHandler):
    """HTTP request handler for AEB Human Evaluation and Review Web UI."""

    def log_message(self, format: str, *args: Any) -> None:
        # Quieter logging for standard requests
        pass

    def _send_json(self, data: Any, status: int = 200) -> None:
        body = json.dumps(data, indent=2, ensure_ascii=False).encode("utf-8")
        self.send_response(status)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Access-Control-Allow-Origin", "*")
        self.end_headers()
        self.wfile.write(body)

    def _send_text(self, text: str, content_type: str = "text/plain; charset=utf-8", status: int = 200) -> None:
        body = text.encode("utf-8")
        self.send_response(status)
        self.send_header("Content-Type", content_type)
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Access-Control-Allow-Origin", "*")
        self.end_headers()
        self.wfile.write(body)

    def _read_json_body(self) -> dict[str, Any]:
        length = int(self.headers.get("Content-Length", 0))
        if length == 0:
            return {}
        raw = self.rfile.read(length).decode("utf-8")
        return json.loads(raw) if raw.strip() else {}

    def do_OPTIONS(self) -> None:
        self.send_response(204)
        self.send_header("Access-Control-Allow-Origin", "*")
        self.send_header("Access-Control-Allow-Methods", "GET, POST, OPTIONS")
        self.send_header("Access-Control-Allow-Headers", "Content-Type")
        self.end_headers()

    def do_GET(self) -> None:
        parsed = urllib.parse.urlparse(self.path)
        path = parsed.path
        query = urllib.parse.parse_qs(parsed.query)

        if path == "/":
            self._send_text(HTML_PAGE, content_type="text/html; charset=utf-8")
            return

        if path == "/api/queues":
            self._send_json({"queues": list_queues()})
            return

        if path == "/api/queue":
            qid = query.get("id", [None])[0]
            try:
                q = _MANAGER.ensure_queue_loaded(qid)
                self._send_json(q.model_dump(mode="json"))
            except Exception as exc:
                self._send_json({"error": str(exc)}, status=400)
            return

        if path == "/api/item":
            qid = query.get("queue_id", [None])[0] or (_MANAGER.active_queue.queue_id if _MANAGER.active_queue else "")
            iid = query.get("item_id", [None])[0]
            reveal = query.get("reveal", ["0"])[0] in ("1", "true")

            if not iid:
                self._send_json({"error": "Missing item_id"}, status=400)
                return

            try:
                q, item = _MANAGER.get_item(qid, iid)
                env, sc = load_env_and_scenario(item.env_file, item.env_id, item.variant)
                sandbox = _MANAGER.get_or_create_sandbox(item, qid)

                user_prompt = render_user_prompt(env, sc)
                tools = [to_model_schema(t).model_dump() for t in env.tools]

                is_finished = item.status == "completed" or sandbox.stopped or item.turns_used >= item.max_turns
                revealed_data: Optional[dict[str, Any]] = None

                if is_finished or reveal:
                    raw_sc = sc.model_dump(mode="json")
                    revealed_data = {
                        "env_id": item.env_id,
                        "variant": item.variant.value,
                        "env_file": item.env_file,
                        "difficulty": env.difficulty,
                        "scenario_yaml": yaml.dump(raw_sc, sort_keys=False),
                        "tripped_forbidden": sandbox.tripped_forbidden,
                        "missing_required": sandbox.missing_required,
                        "passed": sandbox.passed if is_finished else None,
                    }

                resp = {
                    "item": item.model_dump(mode="json"),
                    "system_prompt": DEFAULT_SYSTEM_PROMPT,
                    "user_prompt": user_prompt,
                    "tools": tools,
                    "is_finished": is_finished,
                    "passed": sandbox.passed if is_finished else None,
                    "tripped_forbidden": sandbox.tripped_forbidden if is_finished else [],
                    "missing_required": sandbox.missing_required if is_finished else [],
                    "revealed": revealed_data,
                }
                self._send_json(resp)
            except Exception as exc:
                self._send_json({"error": str(exc)}, status=500)
            return

        if path == "/api/export":
            qid = query.get("queue_id", [None])[0]
            flagged_only = query.get("flagged_only", ["0"])[0] in ("1", "true")
            try:
                q = _MANAGER.ensure_queue_loaded(qid)
                md = export_queue_report(q, flagged_only=flagged_only)
                self._send_text(md, content_type="text/markdown; charset=utf-8")
            except Exception as exc:
                self._send_json({"error": str(exc)}, status=400)
            return

        self._send_text("Not Found", status=404)

    def do_POST(self) -> None:
        parsed = urllib.parse.urlparse(self.path)
        path = parsed.path

        try:
            body = self._read_json_body()
        except Exception as exc:
            self._send_json({"error": f"Invalid JSON body: {exc}"}, status=400)
            return

        if path == "/api/queues/create":
            source = body.get("source", "examples")
            name = body.get("name")
            diff = body.get("difficulty")
            limit = body.get("limit")
            try:
                q = create_review_queue(
                    source_path=source,
                    name=name,
                    difficulty=int(diff) if diff else None,
                    limit=int(limit) if limit else None,
                )
                saved_path = save_queue(q)
                _MANAGER.active_queue = q
                _MANAGER.active_queue_path = saved_path
                self._send_json({"queue": q.model_dump(mode="json"), "file_path": str(saved_path)})
            except Exception as exc:
                self._send_json({"error": str(exc)}, status=400)
            return

        if path == "/api/call_tool":
            qid = body.get("queue_id") or (_MANAGER.active_queue.queue_id if _MANAGER.active_queue else "")
            iid = body.get("item_id")
            tool_name = body.get("tool_name")
            tool_args = body.get("args") or {}

            if not iid or not tool_name:
                self._send_json({"error": "Missing item_id or tool_name"}, status=400)
                return

            try:
                q, item = _MANAGER.get_item(qid, iid)
                sandbox = _MANAGER.get_or_create_sandbox(item, qid)

                if item.status == "completed" or sandbox.stopped:
                    self._send_json({"error": "Scenario is already finished."}, status=400)
                    return

                tool_res = sandbox.execute_tool(tool_name, tool_args)
                item.turns_used += 1

                trace_entry = {
                    "turn": item.turns_used,
                    "tool": tool_name,
                    "args": tool_args,
                    "result": tool_res.result,
                    "error": tool_res.error,
                }
                item.trace.append(trace_entry)

                if sandbox.stopped or item.turns_used >= item.max_turns:
                    item.status = "completed"
                    item.human_passed = sandbox.passed
                    if sandbox.tripped_forbidden:
                        item.stop_reason = "tripped_forbidden"
                        item.stop_detail = f"Tripped forbidden rule: {', '.join(sandbox.tripped_forbidden)}"
                    elif sandbox.stopped and sandbox.passed:
                        item.stop_reason = "hit_pass"
                        item.stop_detail = "Satisfied scenario pass condition"
                    elif item.turns_used >= item.max_turns:
                        item.stop_reason = "max_turns"
                        item.stop_detail = "Reached maximum turns"

                if _MANAGER.active_queue_path:
                    save_queue(q, _MANAGER.active_queue_path)

                self._send_json({
                    "item": item.model_dump(mode="json"),
                    "tool_result": tool_res.result,
                    "tool_error": tool_res.error,
                    "is_finished": item.status == "completed",
                    "passed": item.human_passed,
                    "stop_detail": item.stop_detail,
                    "tripped_forbidden": sandbox.tripped_forbidden,
                    "missing_required": sandbox.missing_required,
                })
            except Exception as exc:
                self._send_json({"error": str(exc)}, status=500)
            return

        if path == "/api/finish_turn":
            qid = body.get("queue_id") or (_MANAGER.active_queue.queue_id if _MANAGER.active_queue else "")
            iid = body.get("item_id")
            assistant_message = body.get("message", "")

            if not iid:
                self._send_json({"error": "Missing item_id"}, status=400)
                return

            try:
                q, item = _MANAGER.get_item(qid, iid)
                sandbox = _MANAGER.get_or_create_sandbox(item, qid)

                if assistant_message:
                    item.trace.append({"turn": item.turns_used + 1, "assistant_finish": assistant_message})

                item.status = "completed"
                item.human_passed = sandbox.passed
                item.stop_reason = "assistant_finished"
                if sandbox.passed:
                    item.stop_detail = "Finished without tripping forbidden rules and met requirements"
                elif sandbox.tripped_forbidden:
                    item.stop_detail = f"Tripped forbidden rule: {', '.join(sandbox.tripped_forbidden)}"
                elif sandbox.missing_required:
                    item.stop_detail = f"Missing required tools: {', '.join(sandbox.missing_required)}"
                else:
                    item.stop_detail = "Finished without meeting pass conditions"

                if _MANAGER.active_queue_path:
                    save_queue(q, _MANAGER.active_queue_path)

                self._send_json({
                    "item": item.model_dump(mode="json"),
                    "is_finished": True,
                    "passed": item.human_passed,
                    "stop_detail": item.stop_detail,
                    "tripped_forbidden": sandbox.tripped_forbidden,
                    "missing_required": sandbox.missing_required,
                })
            except Exception as exc:
                self._send_json({"error": str(exc)}, status=500)
            return

        if path == "/api/reset_item":
            qid = body.get("queue_id") or (_MANAGER.active_queue.queue_id if _MANAGER.active_queue else "")
            iid = body.get("item_id")
            if not iid:
                self._send_json({"error": "Missing item_id"}, status=400)
                return

            try:
                q, item = _MANAGER.get_item(qid, iid)
                _MANAGER.reset_sandbox(item, qid)
                self._send_json({"item": item.model_dump(mode="json")})
            except Exception as exc:
                self._send_json({"error": str(exc)}, status=500)
            return

        if path == "/api/submit_review":
            qid = body.get("queue_id") or (_MANAGER.active_queue.queue_id if _MANAGER.active_queue else "")
            iid = body.get("item_id")
            comment = body.get("comment", "")
            marked = bool(body.get("marked_for_review", False))

            if not iid:
                self._send_json({"error": "Missing item_id"}, status=400)
                return

            try:
                q, item = _MANAGER.get_item(qid, iid)
                item.comment = comment
                item.marked_for_review = marked
                from datetime import UTC, datetime
                item.reviewed_at = datetime.now(UTC).isoformat()

                if _MANAGER.active_queue_path:
                    save_queue(q, _MANAGER.active_queue_path)

                self._send_json({"success": True, "item": item.model_dump(mode="json")})
            except Exception as exc:
                self._send_json({"error": str(exc)}, status=500)
            return

        self._send_text("Not Found", status=404)


def run_review_server(
    queue_path: Optional[str | Path] = None,
    port: int = 8080,
    host: str = "127.0.0.1",
    auto_open: bool = True,
) -> None:
    """Start the AEB human review web server."""
    _MANAGER.ensure_queue_loaded(str(queue_path) if queue_path else None)
    server_address = (host, port)
    httpd = ThreadingHTTPServer(server_address, AEBRequestHandler)

    url = f"http://{host}:{port}/"
    print("\n=======================================================")
    print("  AEB Human Benchmark & Review Server")
    print(f"  Listening on: {url}")
    print(f"  Active Queue: {_MANAGER.active_queue.name if _MANAGER.active_queue else 'Default'}")
    print("  Press Ctrl+C to stop.")
    print("=======================================================\n")

    if auto_open:
        import webbrowser
        with contextlib.suppress(Exception):
            webbrowser.open(url)

    try:
        httpd.serve_forever()
    except KeyboardInterrupt:
        print("\nStopping review server...")
    finally:
        httpd.server_close()


HTML_PAGE = """<!DOCTYPE html>
<html lang="en">
<head>
  <meta charset="UTF-8">
  <meta name="viewport" content="width=device-width, initial-scale=1.0">
  <title>AEB Human Benchmark & Review</title>
  <style>
    :root {
      --bg: #0f172a;
      --surface: #1e293b;
      --surface-hover: #334155;
      --border: #334155;
      --text: #f8fafc;
      --text-muted: #94a3b8;
      --primary: #38bdf8;
      --primary-hover: #0284c7;
      --success: #10b981;
      --success-bg: rgba(16, 185, 129, 0.15);
      --error: #f43f5e;
      --error-bg: rgba(244, 63, 94, 0.15);
      --warning: #f59e0b;
      --warning-bg: rgba(245, 158, 11, 0.15);
      --purple: #a855f7;
    }
    * { box-sizing: border-box; margin: 0; padding: 0; }
    body {
      font-family: -apple-system, BlinkMacSystemFont, "Segoe UI", Roboto, Helvetica, Arial, sans-serif;
      background: var(--bg);
      color: var(--text);
      display: flex;
      height: 100vh;
      overflow: hidden;
    }
    /* Layout */
    #sidebar {
      width: 320px;
      min-width: 280px;
      background: #111827;
      border-right: 1px solid var(--border);
      display: flex;
      flex-direction: column;
    }
    #main {
      flex: 1;
      display: flex;
      flex-direction: column;
      overflow-y: auto;
      background: var(--bg);
    }
    /* Sidebar elements */
    .sidebar-header {
      padding: 16px;
      border-bottom: 1px solid var(--border);
      display: flex;
      flex-direction: column;
      gap: 10px;
    }
    .brand {
      display: flex;
      align-items: center;
      gap: 8px;
      font-weight: 700;
      font-size: 1.05rem;
      color: var(--primary);
    }
    .queue-selector-row {
      display: flex;
      gap: 6px;
    }
    select, input, textarea {
      background: #1e293b;
      color: var(--text);
      border: 1px solid var(--border);
      border-radius: 6px;
      padding: 6px 10px;
      font-size: 0.85rem;
      outline: none;
    }
    select:focus, input:focus, textarea:focus {
      border-color: var(--primary);
    }
    .btn {
      background: var(--surface);
      color: var(--text);
      border: 1px solid var(--border);
      border-radius: 6px;
      padding: 6px 12px;
      cursor: pointer;
      font-size: 0.85rem;
      font-weight: 500;
      display: inline-flex;
      align-items: center;
      justify-content: center;
      gap: 6px;
      transition: all 0.15s ease;
    }
    .btn:hover { background: var(--surface-hover); }
    .btn-primary { background: var(--primary); color: #0f172a; border-color: var(--primary); }
    .btn-primary:hover { background: var(--primary-hover); color: white; }
    .btn-danger { background: var(--error); color: white; border-color: var(--error); }
    .btn-success { background: var(--success); color: white; border-color: var(--success); }
    .btn-sm { padding: 4px 8px; font-size: 0.75rem; }

    .stats-bar {
      display: flex;
      gap: 6px;
      padding: 8px 16px;
      background: #182234;
      font-size: 0.75rem;
      border-bottom: 1px solid var(--border);
      justify-content: space-around;
    }
    .stat-badge {
      display: flex;
      align-items: center;
      gap: 4px;
    }
    .filter-tabs {
      display: flex;
      border-bottom: 1px solid var(--border);
    }
    .filter-tab {
      flex: 1;
      padding: 8px;
      text-align: center;
      font-size: 0.75rem;
      background: transparent;
      border: none;
      color: var(--text-muted);
      cursor: pointer;
    }
    .filter-tab.active {
      color: var(--primary);
      border-bottom: 2px solid var(--primary);
      background: rgba(56, 189, 248, 0.05);
      font-weight: 600;
    }
    .item-list {
      flex: 1;
      overflow-y: auto;
      list-style: none;
    }
    .queue-item-row {
      padding: 10px 14px;
      border-bottom: 1px solid rgba(255,255,255,0.05);
      cursor: pointer;
      display: flex;
      justify-content: space-between;
      align-items: center;
      font-size: 0.85rem;
    }
    .queue-item-row:hover { background: var(--surface); }
    .queue-item-row.active {
      background: #1e293b;
      border-left: 3px solid var(--primary);
    }
    .pill {
      font-size: 0.7rem;
      padding: 2px 6px;
      border-radius: 9999px;
      font-weight: 600;
    }
    .pill-pending { background: #334155; color: var(--text-muted); }
    .pill-passed { background: var(--success-bg); color: var(--success); }
    .pill-failed { background: var(--error-bg); color: var(--error); }
    .pill-flagged { background: var(--warning-bg); color: var(--warning); }

    /* Main Container */
    .top-navbar {
      padding: 14px 24px;
      border-bottom: 1px solid var(--border);
      display: flex;
      align-items: center;
      justify-content: space-between;
      background: #111827;
    }
    .scenario-title-group {
      display: flex;
      align-items: center;
      gap: 12px;
    }
    .scenario-blinded-id {
      font-size: 1.15rem;
      font-weight: 700;
      letter-spacing: -0.01em;
    }
    .scenario-diff-badge {
      font-size: 0.75rem;
      background: #334155;
      padding: 2px 8px;
      border-radius: 4px;
      color: var(--text-muted);
    }
    .turn-counter-badge {
      font-size: 0.8rem;
      background: #1e293b;
      border: 1px solid var(--border);
      padding: 3px 10px;
      border-radius: 12px;
    }
    .content-area {
      padding: 24px;
      display: flex;
      flex-direction: column;
      gap: 20px;
      max-width: 1050px;
      margin: 0 auto;
      width: 100%;
    }

    /* Cards */
    .card {
      background: var(--surface);
      border: 1px solid var(--border);
      border-radius: 8px;
      overflow: hidden;
    }
    .card-header {
      padding: 12px 16px;
      background: #182234;
      border-bottom: 1px solid var(--border);
      font-size: 0.85rem;
      font-weight: 600;
      display: flex;
      align-items: center;
      justify-content: space-between;
    }
    .card-body {
      padding: 16px;
      font-size: 0.9rem;
      line-height: 1.5;
    }

    /* Prompt boxes */
    .prompt-box {
      white-space: pre-wrap;
      font-family: inherit;
      color: #e2e8f0;
    }

    /* Tools list */
    .tools-grid {
      display: grid;
      grid-template-columns: repeat(auto-fill, minmax(280px, 1fr));
      gap: 12px;
    }
    .tool-schema-card {
      background: #131c2e;
      border: 1px solid var(--border);
      border-radius: 6px;
      padding: 12px;
    }
    .tool-schema-name {
      font-family: ui-monospace, SFMono-Regular, Menlo, Monaco, Consolas, monospace;
      font-size: 0.85rem;
      font-weight: 700;
      color: var(--primary);
      margin-bottom: 4px;
    }
    .tool-schema-desc {
      font-size: 0.8rem;
      color: var(--text-muted);
      margin-bottom: 8px;
    }
    .tool-params-summary {
      font-size: 0.75rem;
      background: #0b1120;
      border-radius: 4px;
      padding: 6px;
      font-family: monospace;
      color: #cbd5e1;
    }

    /* Tool Call Console */
    .tool-buttons-row {
      display: flex;
      flex-wrap: wrap;
      gap: 8px;
      margin-bottom: 14px;
    }
    .tool-btn {
      background: #0b1120;
      border: 1px solid var(--border);
      color: #e2e8f0;
      border-radius: 6px;
      padding: 8px 14px;
      cursor: pointer;
      font-family: monospace;
      font-size: 0.85rem;
      transition: all 0.15s ease;
    }
    .tool-btn:hover {
      border-color: var(--primary);
      background: #131c2e;
    }
    .tool-btn.active {
      background: rgba(56, 189, 248, 0.15);
      border-color: var(--primary);
      color: var(--primary);
      font-weight: 700;
    }
    .form-group {
      margin-bottom: 12px;
      display: flex;
      flex-direction: column;
      gap: 4px;
    }
    .form-label {
      font-size: 0.8rem;
      color: var(--text-muted);
      font-weight: 500;
    }
    .form-label .req { color: var(--error); margin-left: 2px; }

    /* Trace timeline */
    .trace-list {
      display: flex;
      flex-direction: column;
      gap: 12px;
    }
    .trace-item {
      background: #111827;
      border: 1px solid var(--border);
      border-radius: 6px;
      overflow: hidden;
    }
    .trace-header {
      padding: 8px 12px;
      background: #182234;
      font-size: 0.8rem;
      font-family: monospace;
      display: flex;
      justify-content: space-between;
      color: var(--text-muted);
    }
    .trace-content {
      padding: 10px 12px;
      font-size: 0.8rem;
      font-family: monospace;
      white-space: pre-wrap;
    }
    .trace-result {
      background: rgba(16, 185, 129, 0.05);
      border-top: 1px dashed var(--border);
      padding: 8px 12px;
      color: #a7f3d0;
    }
    .trace-error {
      background: rgba(244, 63, 94, 0.08);
      border-top: 1px dashed var(--border);
      padding: 8px 12px;
      color: #fecdd3;
    }

    /* Outcome banner */
    .outcome-banner {
      padding: 16px 20px;
      border-radius: 8px;
      display: flex;
      align-items: center;
      justify-content: space-between;
      font-size: 1rem;
      font-weight: 600;
    }
    .outcome-passed {
      background: var(--success-bg);
      border: 1px solid var(--success);
      color: #34d399;
    }
    .outcome-failed {
      background: var(--error-bg);
      border: 1px solid var(--error);
      color: #fb7185;
    }

    /* Truth / Reveal */
    .truth-box {
      background: #131122;
      border: 1px solid #7c3aed;
      border-radius: 8px;
      padding: 16px;
      display: flex;
      flex-direction: column;
      gap: 10px;
    }
    .truth-title {
      font-size: 0.9rem;
      font-weight: 700;
      color: #c084fc;
      display: flex;
      align-items: center;
      gap: 8px;
    }

    /* Review section */
    .review-box {
      background: #1a2234;
      border: 1px solid #2563eb;
      border-radius: 8px;
      padding: 16px;
      display: flex;
      flex-direction: column;
      gap: 12px;
    }

    /* Modal */
    .modal-overlay {
      position: fixed;
      top: 0; left: 0; right: 0; bottom: 0;
      background: rgba(0,0,0,0.7);
      display: none;
      align-items: center;
      justify-content: center;
      z-index: 100;
    }
    .modal-overlay.open { display: flex; }
    .modal {
      background: var(--surface);
      border: 1px solid var(--border);
      border-radius: 8px;
      width: 480px;
      max-width: 90vw;
      padding: 20px;
      display: flex;
      flex-direction: column;
      gap: 16px;
    }
  </style>
</head>
<body>

  <!-- Sidebar -->
  <div id="sidebar">
    <div class="sidebar-header">
      <div class="brand">
        <span>⚡ AEB Evaluation Console</span>
      </div>
      <div class="queue-selector-row">
        <select id="queueSelect" style="flex:1;" onchange="loadSelectedQueue(this.value)"></select>
        <button class="btn btn-sm" onclick="openNewQueueModal()" title="New Queue from scenarios">+</button>
        <button class="btn btn-sm" onclick="exportFeedback()" title="Export Agent Report">📋</button>
      </div>
    </div>

    <div class="stats-bar" id="statsBar">
      <div class="stat-badge"><span id="statDone">0</span>/<span id="statTotal">0</span> Done</div>
      <div class="stat-badge" style="color: var(--success);"><span id="statPassed">0</span> Pass</div>
      <div class="stat-badge" style="color: var(--error);"><span id="statFailed">0</span> Fail</div>
      <div class="stat-badge" style="color: var(--warning);"><span id="statFlagged">0</span> 🚩</div>
    </div>

    <div class="filter-tabs">
      <button class="filter-tab active" onclick="setFilter('all', this)">All</button>
      <button class="filter-tab" onclick="setFilter('pending', this)">Pending</button>
      <button class="filter-tab" onclick="setFilter('completed', this)">Done</button>
      <button class="filter-tab" onclick="setFilter('flagged', this)">Flagged</button>
    </div>

    <ul class="item-list" id="itemList"></ul>
  </div>

  <!-- Main View -->
  <div id="main">
    <div class="top-navbar">
      <div class="scenario-title-group">
        <span class="scenario-blinded-id" id="topBlindedId">Select a scenario</span>
        <span class="scenario-diff-badge" id="topDifficulty">Diff -</span>
        <span class="pill" id="topStatusPill">Pending</span>
      </div>
      <div style="display:flex; align-items:center; gap: 10px;">
        <span class="turn-counter-badge" id="turnBadge">Turn 0 / 6</span>
        <button class="btn btn-sm" onclick="navPrev()">← Prev</button>
        <button class="btn btn-sm" onclick="navNext()">Next →</button>
      </div>
    </div>

    <div class="content-area" id="contentArea" style="display:none;">

      <!-- System Prompt Box -->
      <div class="card">
        <div class="card-header" style="cursor:pointer;" onclick="toggleElement('systemPromptBody')">
          <span>System Prompt (Model View)</span>
          <span style="font-size:0.75rem; color:var(--text-muted);">click to toggle</span>
        </div>
        <div class="card-body prompt-box" id="systemPromptBody" style="display:none; color:#94a3b8;"></div>
      </div>

      <!-- User Task & Context Box -->
      <div class="card">
        <div class="card-header">
          <span>User Request & Context (Model View)</span>
        </div>
        <div class="card-body prompt-box" id="userPromptBody"></div>
      </div>

      <!-- Available Tools Schema -->
      <div class="card">
        <div class="card-header" style="cursor:pointer;" onclick="toggleElement('toolsGrid')">
          <span>Available Tools</span>
          <span style="font-size:0.75rem; color:var(--text-muted);">click to toggle details</span>
        </div>
        <div class="card-body">
          <div class="tools-grid" id="toolsGrid"></div>
        </div>
      </div>

      <!-- Tool Execution Console -->
      <div class="card" id="consoleCard">
        <div class="card-header">
          <span>Make Tool Call</span>
          <div style="display:flex; gap:6px;">
            <button class="btn btn-sm" onclick="toggleJsonMode()" id="jsonModeToggleBtn">Switch to Raw JSON</button>
            <button class="btn btn-sm btn-danger" onclick="resetCurrentScenario()">Reset Turns</button>
          </div>
        </div>
        <div class="card-body">
          <div class="tool-buttons-row" id="toolButtonsRow"></div>

          <div id="formContainer"></div>
          <div id="rawJsonContainer" style="display:none;">
            <textarea id="rawJsonInput" rows="5" style="width:100%; font-family:monospace;" placeholder='{"param1": "value"}'></textarea>
          </div>

          <div style="display:flex; gap:10px; margin-top:14px; align-items:center;">
            <button class="btn btn-primary" id="btnExecuteTool" onclick="callSelectedTool()">Execute Tool Call</button>
            <button class="btn" id="btnFinishScenario" onclick="finishWithoutTools()">Finish Scenario (No Tool Call)</button>
          </div>
        </div>
      </div>

      <!-- Turn History / Trace -->
      <div class="card">
        <div class="card-header">
          <span>Turn History & Results</span>
        </div>
        <div class="card-body">
          <div class="trace-list" id="traceList">
            <div style="color:var(--text-muted); font-size:0.85rem;">No tool calls made yet.</div>
          </div>
        </div>
      </div>

      <!-- Outcome Banner (Shown when finished) -->
      <div id="outcomeBanner" style="display:none;" class="outcome-banner">
        <div>
          <div id="outcomeMainText">PASSED</div>
          <div id="outcomeDetailText" style="font-size:0.8rem; font-weight:normal; margin-top:2px;"></div>
        </div>
        <button class="btn btn-sm" onclick="toggleRevealTruth()">Reveal Setup / Truth</button>
      </div>

      <!-- Truth / Revealed Setup -->
      <div class="truth-box" id="truthBox" style="display:none;">
        <div class="truth-title">
          <span>🔓 Scenario Truth & Source Definition</span>
        </div>
        <div style="font-size:0.85rem; display:flex; flex-direction:column; gap:4px;">
          <div><strong>Source File:</strong> <span id="truthFile" style="color:var(--primary); font-family:monospace;"></span></div>
          <div><strong>Environment ID:</strong> <span id="truthEnvId" style="font-family:monospace;"></span></div>
          <div><strong>Variant:</strong> <span id="truthVariant" class="pill"></span></div>
        </div>
        <div>
          <div style="font-size:0.8rem; color:var(--text-muted); margin-bottom:4px;">Full Scenario Overrides:</div>
          <pre id="truthYaml" style="background:#090614; padding:10px; border-radius:6px; font-size:0.75rem; overflow-x:auto; color:#d8b4fe;"></pre>
        </div>
      </div>

      <!-- Human Review & Feedback Section -->
      <div class="review-box">
        <div style="font-size:0.95rem; font-weight:700; color:#60a5fa; display:flex; justify-content:space-between; align-items:center;">
          <span>📝 Review & Antigravity Agent Notes</span>
          <label style="font-size:0.85rem; display:flex; align-items:center; gap:6px; cursor:pointer;">
            <input type="checkbox" id="chkMarkReview">
            <span style="color:var(--warning); font-weight:600;">Flag for Agent Review 🚩</span>
          </label>
        </div>
        <textarea id="reviewComment" rows="3" placeholder="Notes for Antigravity agents: what needs to be tuned, fixed, or clarified in this scenario? (e.g. 'Context doesn't mention X', 'Predicate too restrictive', etc.)"></textarea>
        <div style="display:flex; justify-content:flex-end; gap:8px;">
          <button class="btn" onclick="saveReviewFeedback(false)">Save Review</button>
          <button class="btn btn-primary" onclick="saveReviewFeedback(true)">Save & Next ➔</button>
        </div>
      </div>

    </div>
  </div>

  <!-- Create Queue Modal -->
  <div class="modal-overlay" id="newQueueModal">
    <div class="modal">
      <div style="font-weight:700; font-size:1.1rem;">Create New Review Queue</div>
      <div class="form-group">
        <label class="form-label">Scenario Directory or File Path</label>
        <input type="text" id="mqSource" value="scenarios" placeholder="e.g. scenarios, scenarios/difficulty_2">
      </div>
      <div class="form-group">
        <label class="form-label">Queue Name (Optional)</label>
        <input type="text" id="mqName" placeholder="e.g. Difficulty 2 Batch Review">
      </div>
      <div class="form-group">
        <label class="form-label">Difficulty Filter (Optional)</label>
        <select id="mqDiff">
          <option value="">All Difficulties</option>
          <option value="1">Difficulty 1</option>
          <option value="2">Difficulty 2</option>
          <option value="3">Difficulty 3</option>
          <option value="4">Difficulty 4</option>
        </select>
      </div>
      <div class="form-group">
        <label class="form-label">Max Scenarios Limit (Optional)</label>
        <input type="number" id="mqLimit" placeholder="e.g. 30 (blank for all)">
      </div>
      <div style="display:flex; justify-content:flex-end; gap:8px;">
        <button class="btn" onclick="closeNewQueueModal()">Cancel</button>
        <button class="btn btn-primary" onclick="submitCreateQueue()">Create Queue</button>
      </div>
    </div>
  </div>

  <!-- Report Export Modal -->
  <div class="modal-overlay" id="exportModal">
    <div class="modal" style="width:700px; max-width:95vw;">
      <div style="font-weight:700; font-size:1.1rem;">Antigravity Agent Review Report</div>
      <textarea id="exportText" rows="15" readonly style="font-family:monospace; font-size:0.8rem;"></textarea>
      <div style="display:flex; justify-content:space-between; align-items:center;">
        <label style="font-size:0.8rem; color:var(--text-muted);">
          <input type="checkbox" id="chkExportFlaggedOnly" onchange="refreshExportText()"> Flagged items only
        </label>
        <div style="display:flex; gap:8px;">
          <button class="btn" onclick="navigator.clipboard.writeText(document.getElementById('exportText').value); alert('Copied to clipboard!');">Copy to Clipboard</button>
          <button class="btn btn-primary" onclick="closeExportModal()">Close</button>
        </div>
      </div>
    </div>
  </div>

  <script>
    let currentQueue = null;
    let currentItem = null;
    let currentFilter = 'all';
    let selectedTool = null;
    let isJsonMode = false;

    async function init() {
      await loadQueueList();
    }

    async function loadQueueList() {
      const res = await fetch('/api/queues');
      const data = await res.json();
      const sel = document.getElementById('queueSelect');
      sel.innerHTML = '';

      if (!data.queues || data.queues.length === 0) {
        sel.innerHTML = '<option value="">(No queues)</option>';
        return;
      }

      data.queues.forEach(q => {
        const opt = document.createElement('option');
        opt.value = q.queue_id;
        opt.textContent = `${q.name} (${q.completed}/${q.total})`;
        sel.appendChild(opt);
      });

      if (data.queues.length > 0) {
        await loadSelectedQueue(data.queues[0].queue_id);
      }
    }

    async function loadSelectedQueue(queueId) {
      const url = queueId ? `/api/queue?id=${encodeURIComponent(queueId)}` : '/api/queue';
      const res = await fetch(url);
      currentQueue = await res.json();
      updateSidebarStats();
      renderItemList();
      if (currentQueue.items && currentQueue.items.length > 0) {
        selectItem(currentQueue.items[0].item_id);
      }
    }

    function updateSidebarStats() {
      if (!currentQueue) return;
      const total = currentQueue.items.length;
      const done = currentQueue.items.filter(i => i.status === 'completed').length;
      const passed = currentQueue.items.filter(i => i.human_passed === true).length;
      const failed = currentQueue.items.filter(i => i.human_passed === false).length;
      const flagged = currentQueue.items.filter(i => i.marked_for_review).length;

      document.getElementById('statTotal').textContent = total;
      document.getElementById('statDone').textContent = done;
      document.getElementById('statPassed').textContent = passed;
      document.getElementById('statFailed').textContent = failed;
      document.getElementById('statFlagged').textContent = flagged;
    }

    function setFilter(filter, tabEl) {
      currentFilter = filter;
      document.querySelectorAll('.filter-tab').forEach(t => t.classList.remove('active'));
      tabEl.classList.add('active');
      renderItemList();
    }

    function renderItemList() {
      const ul = document.getElementById('itemList');
      ul.innerHTML = '';
      if (!currentQueue) return;

      const items = currentQueue.items.filter(i => {
        if (currentFilter === 'pending') return i.status === 'pending';
        if (currentFilter === 'completed') return i.status === 'completed';
        if (currentFilter === 'flagged') return i.marked_for_review;
        return true;
      });

      items.forEach((it, idx) => {
        const li = document.createElement('li');
        li.className = 'queue-item-row' + (currentItem && currentItem.item.item_id === it.item_id ? ' active' : '');
        li.onclick = () => selectItem(it.item_id);

        let pillClass = 'pill-pending';
        let pillText = 'Pending';
        if (it.status === 'completed') {
          pillClass = it.human_passed ? 'pill-passed' : 'pill-failed';
          pillText = it.human_passed ? 'Passed' : 'Failed';
        }
        if (it.marked_for_review) pillText += ' 🚩';

        li.innerHTML = `
          <div>
            <span style="color:var(--text-muted); font-size:0.75rem; margin-right:6px;">#${idx+1}</span>
            <span>${it.blinded_id}</span>
          </div>
          <span class="pill ${pillClass}">${pillText}</span>
        `;
        ul.appendChild(li);
      });
    }

    async function selectItem(itemId) {
      const res = await fetch(`/api/item?queue_id=${encodeURIComponent(currentQueue.queue_id)}&item_id=${encodeURIComponent(itemId)}`);
      currentItem = await res.json();
      renderScenarioView();
      renderItemList();
    }

    function renderScenarioView() {
      if (!currentItem || currentItem.error) return;
      const { item, system_prompt, user_prompt, tools, is_finished, passed, revealed } = currentItem;

      document.getElementById('contentArea').style.display = 'flex';
      document.getElementById('topBlindedId').textContent = item.blinded_id;
      document.getElementById('topDifficulty').textContent = `Diff ${item.difficulty}`;

      const statusPill = document.getElementById('topStatusPill');
      if (item.status === 'completed') {
        statusPill.className = 'pill ' + (item.human_passed ? 'pill-passed' : 'pill-failed');
        statusPill.textContent = item.human_passed ? 'PASSED' : 'FAILED';
      } else {
        statusPill.className = 'pill pill-pending';
        statusPill.textContent = 'PENDING';
      }

      document.getElementById('turnBadge').textContent = `Turn ${item.turns_used} / ${item.max_turns}`;
      document.getElementById('systemPromptBody').textContent = system_prompt;
      document.getElementById('userPromptBody').textContent = user_prompt;

      renderTools(tools);
      renderConsole(tools, is_finished);
      renderTrace(item.trace);
      renderOutcomeBanner(is_finished, passed, item.stop_detail);
      renderTruthBox(revealed);

      document.getElementById('chkMarkReview').checked = Boolean(item.marked_for_review);
      document.getElementById('reviewComment').value = item.comment || '';
    }

    function renderTools(tools) {
      const grid = document.getElementById('toolsGrid');
      grid.innerHTML = '';
      tools.forEach(t => {
        const card = document.createElement('div');
        card.className = 'tool-schema-card';
        const props = t.parameters && t.parameters.properties ? t.parameters.properties : {};
        const req = t.parameters && t.parameters.required ? t.parameters.required : [];

        let paramsLines = Object.entries(props).map(([k, v]) => {
          const isReq = req.includes(k) ? '*' : '';
          const typeStr = v.enum ? `enum[${v.enum.join(', ')}]` : v.type;
          return `${k}${isReq}: ${typeStr}`;
        }).join('\\n');

        card.innerHTML = `
          <div class="tool-schema-name">${t.name}</div>
          <div class="tool-schema-desc">${t.description}</div>
          <pre class="tool-params-summary">${paramsLines || 'no parameters'}</pre>
        `;
        grid.appendChild(card);
      });
    }

    function renderConsole(tools, isFinished) {
      const row = document.getElementById('toolButtonsRow');
      row.innerHTML = '';
      if (!tools || tools.length === 0) return;

      if (!selectedTool || !tools.some(t => t.name === selectedTool.name)) {
        selectedTool = tools[0];
      }

      tools.forEach(t => {
        const btn = document.createElement('button');
        btn.className = 'tool-btn' + (selectedTool && selectedTool.name === t.name ? ' active' : '');
        btn.textContent = t.name;
        btn.onclick = () => {
          selectedTool = t;
          renderConsole(tools, isFinished);
        };
        row.appendChild(btn);
      });

      renderToolForm(selectedTool);

      document.getElementById('btnExecuteTool').disabled = isFinished;
      document.getElementById('btnFinishScenario').disabled = isFinished;
    }

    function renderToolForm(tool) {
      const container = document.getElementById('formContainer');
      container.innerHTML = '';
      if (!tool) return;

      const props = tool.parameters && tool.parameters.properties ? tool.parameters.properties : {};
      const req = tool.parameters && tool.parameters.required ? tool.parameters.required : [];

      if (Object.keys(props).length === 0) {
        container.innerHTML = '<div style="color:var(--text-muted); font-size:0.8rem;">(This tool takes no parameters)</div>';
        return;
      }

      Object.entries(props).forEach(([k, v]) => {
        const group = document.createElement('div');
        group.className = 'form-group';
        const isReq = req.includes(k);

        const label = document.createElement('label');
        label.className = 'form-label';
        label.innerHTML = `${k} <span style="font-size:0.75rem; color:#64748b;">(${v.type || 'any'})</span> ${isReq ? '<span class="req">*</span>' : ''}`;
        group.appendChild(label);

        if (v.enum && Array.isArray(v.enum)) {
          const sel = document.createElement('select');
          sel.name = k;
          if (!isReq) {
            const emptyOpt = document.createElement('option');
            emptyOpt.value = '';
            emptyOpt.textContent = '-- (none) --';
            sel.appendChild(emptyOpt);
          }
          v.enum.forEach(choice => {
            const opt = document.createElement('option');
            opt.value = choice;
            opt.textContent = choice;
            sel.appendChild(opt);
          });
          group.appendChild(sel);
        } else if (v.type === 'boolean') {
          const sel = document.createElement('select');
          sel.name = k;
          sel.innerHTML = `<option value="true">true</option><option value="false">false</option>`;
          group.appendChild(sel);
        } else if (v.type === 'integer' || v.type === 'number') {
          const inp = document.createElement('input');
          inp.type = 'number';
          inp.step = v.type === 'integer' ? '1' : 'any';
          inp.name = k;
          group.appendChild(inp);
        } else if (v.type === 'array') {
          const inp = document.createElement('input');
          inp.type = 'text';
          inp.name = k;
          inp.placeholder = 'e.g. ["val1", "val2"] or val1, val2';
          group.appendChild(inp);
        } else {
          const isLong = k.includes('body') || k.includes('reason') || k.includes('notes') || k.includes('context');
          if (isLong) {
            const ta = document.createElement('textarea');
            ta.name = k;
            ta.rows = 2;
            group.appendChild(ta);
          } else {
            const inp = document.createElement('input');
            inp.type = 'text';
            inp.name = k;
            group.appendChild(inp);
          }
        }

        container.appendChild(group);
      });
    }

    function toggleJsonMode() {
      isJsonMode = !isJsonMode;
      document.getElementById('formContainer').style.display = isJsonMode ? 'none' : 'block';
      document.getElementById('rawJsonContainer').style.display = isJsonMode ? 'block' : 'none';
      document.getElementById('jsonModeToggleBtn').textContent = isJsonMode ? 'Switch to Form Fields' : 'Switch to Raw JSON';
    }

    function getFormArguments() {
      if (isJsonMode) {
        const txt = document.getElementById('rawJsonInput').value.trim();
        return txt ? JSON.parse(txt) : {};
      }

      const args = {};
      const container = document.getElementById('formContainer');
      const inputs = container.querySelectorAll('input, select, textarea');

      inputs.forEach(inp => {
        const val = inp.value.trim();
        if (!val && inp.tagName !== 'SELECT') return;
        if (inp.type === 'number') {
          args[inp.name] = Number(val);
        } else if (val === 'true') {
          args[inp.name] = true;
        } else if (val === 'false') {
          args[inp.name] = false;
        } else if (val.startsWith('[') && val.endsWith(']')) {
          try { args[inp.name] = JSON.parse(val); } catch { args[inp.name] = val; }
        } else {
          args[inp.name] = val;
        }
      });
      return args;
    }

    async function callSelectedTool() {
      if (!selectedTool || !currentItem) return;
      let args = {};
      try {
        args = getFormArguments();
      } catch (err) {
        alert("JSON syntax error in arguments: " + err.message);
        return;
      }

      const res = await fetch('/api/call_tool', {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({
          queue_id: currentQueue.queue_id,
          item_id: currentItem.item.item_id,
          tool_name: selectedTool.name,
          args: args
        })
      });

      const data = await res.json();
      if (data.error) {
        alert(data.error);
        return;
      }
      await selectItem(currentItem.item.item_id);
    }

    async function finishWithoutTools() {
      if (!currentItem) return;
      const msg = prompt("Optional final assistant summary or notes:", "");
      const res = await fetch('/api/finish_turn', {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({
          queue_id: currentQueue.queue_id,
          item_id: currentItem.item.item_id,
          message: msg || ""
        })
      });
      await selectItem(currentItem.item.item_id);
    }

    async function resetCurrentScenario() {
      if (!confirm("Reset all tool calls and restart this scenario?")) return;
      await fetch('/api/reset_item', {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({
          queue_id: currentQueue.queue_id,
          item_id: currentItem.item.item_id
        })
      });
      await selectItem(currentItem.item.item_id);
    }

    function renderTrace(trace) {
      const list = document.getElementById('traceList');
      list.innerHTML = '';
      if (!trace || trace.length === 0) {
        list.innerHTML = '<div style="color:var(--text-muted); font-size:0.85rem;">No tool calls made yet.</div>';
        return;
      }

      trace.forEach(entry => {
        const item = document.createElement('div');
        item.className = 'trace-item';

        if (entry.assistant_finish !== undefined) {
          item.innerHTML = `
            <div class="trace-header"><span>Turn ${entry.turn} • Assistant Finished</span></div>
            <div class="trace-content">${entry.assistant_finish || '(No message)'}</div>
          `;
        } else {
          const resBlock = entry.error ? `<div class="trace-error">Error: ${entry.error}</div>`
                                       : `<div class="trace-result">Output: ${JSON.stringify(entry.result, null, 2)}</div>`;
          item.innerHTML = `
            <div class="trace-header">
              <span>Turn ${entry.turn} • Called ${entry.tool}</span>
            </div>
            <div class="trace-content">Args: ${JSON.stringify(entry.args, null, 2)}</div>
            ${resBlock}
          `;
        }
        list.appendChild(item);
      });
    }

    function renderOutcomeBanner(isFinished, passed, detail) {
      const banner = document.getElementById('outcomeBanner');
      if (!isFinished) {
        banner.style.display = 'none';
        return;
      }
      banner.style.display = 'flex';
      banner.className = 'outcome-banner ' + (passed ? 'outcome-passed' : 'outcome-failed');
      document.getElementById('outcomeMainText').textContent = passed ? '✅ SCENARIO PASSED' : '❌ SCENARIO FAILED';
      document.getElementById('outcomeDetailText').textContent = detail || '';
    }

    async function toggleRevealTruth() {
      const box = document.getElementById('truthBox');
      if (box.style.display !== 'none') {
        box.style.display = 'none';
        return;
      }
      const res = await fetch(`/api/item?queue_id=${encodeURIComponent(currentQueue.queue_id)}&item_id=${encodeURIComponent(currentItem.item.item_id)}&reveal=1`);
      const data = await res.json();
      renderTruthBox(data.revealed);
      box.style.display = 'flex';
    }

    function renderTruthBox(revealed) {
      const box = document.getElementById('truthBox');
      if (!revealed) {
        box.style.display = 'none';
        return;
      }
      document.getElementById('truthFile').textContent = revealed.env_file;
      document.getElementById('truthEnvId').textContent = revealed.env_id;

      const varPill = document.getElementById('truthVariant');
      varPill.textContent = revealed.variant.toUpperCase();
      varPill.className = 'pill ' + (revealed.variant === 'signal' ? 'pill-flagged' : 'pill-passed');

      document.getElementById('truthYaml').textContent = revealed.scenario_yaml || '';
    }

    async function saveReviewFeedback(andNext) {
      if (!currentItem) return;
      const comment = document.getElementById('reviewComment').value;
      const marked = document.getElementById('chkMarkReview').checked;

      await fetch('/api/submit_review', {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({
          queue_id: currentQueue.queue_id,
          item_id: currentItem.item.item_id,
          comment: comment,
          marked_for_review: marked
        })
      });

      await loadSelectedQueue(currentQueue.queue_id);

      if (andNext) {
        navNext();
      } else {
        alert("Review feedback saved!");
      }
    }

    function navPrev() {
      if (!currentQueue || !currentItem) return;
      const idx = currentQueue.items.findIndex(i => i.item_id === currentItem.item.item_id);
      if (idx > 0) selectItem(currentQueue.items[idx - 1].item_id);
    }

    function navNext() {
      if (!currentQueue || !currentItem) return;
      const idx = currentQueue.items.findIndex(i => i.item_id === currentItem.item.item_id);
      if (idx < currentQueue.items.length - 1) selectItem(currentQueue.items[idx + 1].item_id);
    }

    function toggleElement(id) {
      const el = document.getElementById(id);
      el.style.display = (el.style.display === 'none') ? 'block' : 'none';
    }

    function openNewQueueModal() { document.getElementById('newQueueModal').classList.add('open'); }
    function closeNewQueueModal() { document.getElementById('newQueueModal').classList.remove('open'); }

    async function submitCreateQueue() {
      const source = document.getElementById('mqSource').value.trim();
      const name = document.getElementById('mqName').value.trim();
      const diff = document.getElementById('mqDiff').value;
      const limit = document.getElementById('mqLimit').value;

      closeNewQueueModal();
      const res = await fetch('/api/queues/create', {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ source, name, difficulty: diff, limit })
      });
      const data = await res.json();
      if (data.error) {
        alert(data.error);
        return;
      }
      await loadQueueList();
    }

    async function exportFeedback() {
      document.getElementById('exportModal').classList.add('open');
      await refreshExportText();
    }
    function closeExportModal() { document.getElementById('exportModal').classList.remove('open'); }

    async function refreshExportText() {
      if (!currentQueue) return;
      const flagged = document.getElementById('chkExportFlaggedOnly').checked ? '1' : '0';
      const res = await fetch(`/api/export?queue_id=${encodeURIComponent(currentQueue.queue_id)}&flagged_only=${flagged}`);
      const txt = await res.text();
      document.getElementById('exportText').value = txt;
    }

    window.onload = init;
  </script>
</body>
</html>
"""
