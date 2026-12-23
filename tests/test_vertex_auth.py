"""Unit tests for Vertex AI OAuth token resolution."""

from __future__ import annotations

from pathlib import Path
from typing import Any

import pytest

from aeb.models import http


@pytest.fixture(autouse=True)
def _reset_token_env_and_cache(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.delenv("CLOUDSDK_AUTH_ACCESS_TOKEN", raising=False)
    monkeypatch.delenv("VERTEX_ACCESS_TOKEN", raising=False)
    monkeypatch.delenv("CLOUDSDK_AUTH_ACCESS_TOKEN_FILE", raising=False)
    http.clear_gcloud_token_cache()


def test_resolve_vertex_token_prefers_env_var(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("VERTEX_ACCESS_TOKEN", "  env-tok-123  ")
    assert http.resolve_vertex_token() == "env-tok-123"


def test_resolve_vertex_token_reads_token_file(tmp_path: Path) -> None:
    tok_file = tmp_path / "token.txt"
    tok_file.write_text("file-tok-456\n", encoding="utf-8")
    assert http.resolve_vertex_token(str(tok_file)) == "file-tok-456"


def test_resolve_vertex_token_falls_back_to_gcloud_and_caches(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    calls: list[list[str]] = []

    def fake_check_output(cmd: list[str], **kwargs: Any) -> str:
        _ = kwargs
        calls.append(cmd)
        return "gcloud-tok-789\n"

    monkeypatch.setattr(http, "_REMOTE_TOKEN_PATH", "/nonexistent/remote/access_token")
    monkeypatch.setattr(http.shutil, "which", lambda name: "/usr/bin/gcloud" if name == "gcloud" else None)
    monkeypatch.setattr(http.subprocess, "check_output", fake_check_output)

    assert http.resolve_vertex_token() == "gcloud-tok-789"
    assert http.resolve_vertex_token() == "gcloud-tok-789"
    assert len(calls) == 1


def test_resolve_vertex_token_raises_when_all_sources_missing(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(http, "_REMOTE_TOKEN_PATH", "/nonexistent/remote/access_token")
    monkeypatch.setattr(http.shutil, "which", lambda _name: None)

    with pytest.raises(RuntimeError, match="Missing Vertex AI OAuth access token"):
        http.resolve_vertex_token()
