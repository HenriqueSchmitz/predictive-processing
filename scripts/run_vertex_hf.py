#!/usr/bin/env python3
"""Bootstrap script executed inside a Vertex AI Custom Job GPU container.

Downloads the repo tarball from GCS, installs lightweight runtime deps, runs
`aeb run` against the configured local HuggingFace model, periodically syncs
checkpoints to GCS, and uploads final results/logs on exit.
"""

from __future__ import annotations

import os
import subprocess
import sys
import tarfile
import threading
import time
from pathlib import Path


def _upload_tree(local_dir: Path, bucket_name: str, prefix: str) -> None:
    from google.cloud import storage

    if not local_dir.exists():
        return
    client = storage.Client()
    bucket = client.bucket(bucket_name)
    for path in local_dir.rglob("*"):
        if not path.is_file():
            continue
        rel = path.relative_to(local_dir).as_posix()
        blob = bucket.blob(f"{prefix.rstrip('/')}/{rel}")
        blob.upload_from_filename(str(path))


def _parse_gcs_uri(uri: str) -> tuple[str, str]:
    assert uri.startswith("gs://"), f"Expected gs:// URI, got {uri}"
    rest = uri[len("gs://") :]
    bucket, _, blob = rest.partition("/")
    return bucket, blob


def main() -> int:
    bundle_uri = os.environ["AEB_BUNDLE_GCS_URI"]
    output_uri = os.environ["AEB_OUTPUT_GCS_URI"]
    model_id = os.environ.get("AEB_MODEL_ID", "qwen2.5-7b-instruct-hf")
    run_id = os.environ.get("AEB_RUN_ID", "vertex-hf-run")
    limit = os.environ.get("AEB_LIMIT", "").strip()

    workdir = Path("/tmp/aeb_job")
    workdir.mkdir(parents=True, exist_ok=True)
    bundle_path = workdir / "bundle.tar.gz"
    out_dir = workdir / "runs"
    run_dir = out_dir / run_id

    print(f"[bootstrap] python={sys.version}", flush=True)
    print("[bootstrap] pinning preinstalled torch and installing runtime deps...", flush=True)
    constraints_path = workdir / "constraints.txt"
    torch_ver = subprocess.check_output(
        [sys.executable, "-c", "import torch; print(torch.__version__)"],
        text=True,
    ).strip()
    print(f"[bootstrap] preinstalled torch={torch_ver}", flush=True)
    constraints_path.write_text(f"torch=={torch_ver}\n", encoding="utf-8")
    subprocess.check_call(
        [
            sys.executable,
            "-m",
            "pip",
            "install",
            "-q",
            "-c",
            str(constraints_path),
            "google-cloud-storage",
            "transformers>=4.46,<5",
            "accelerate>=1.0,<2",
            "pydantic>=2.7,<3",
            "jsonschema>=4.22,<5",
            "pyyaml>=6.0,<7",
            "httpx>=0.27,<1",
        ]
    )

    from google.cloud import storage

    b_bucket, b_blob = _parse_gcs_uri(bundle_uri)
    o_bucket, o_prefix = _parse_gcs_uri(output_uri)

    print(f"[bootstrap] downloading {bundle_uri}...", flush=True)
    storage.Client().bucket(b_bucket).blob(b_blob).download_to_filename(str(bundle_path))
    with tarfile.open(bundle_path, "r:gz") as tf:
        tf.extractall(workdir)

    env = os.environ.copy()
    env["PYTHONPATH"] = str(workdir / "src")
    env["TOKENIZERS_PARALLELISM"] = "false"

    cmd = [
        sys.executable,
        "-m",
        "aeb.cli",
        "run",
        "--scenarios",
        str(workdir / "scenarios"),
        "--models-config",
        str(workdir / "configs" / "models.yaml"),
        "--model",
        model_id,
        "--out-dir",
        str(out_dir),
        "--run-id",
        run_id,
        "--workers",
        "1",
    ]
    if limit:
        cmd.extend(["--limit", limit])

    stop_sync = threading.Event()

    def _sync_loop() -> None:
        while not stop_sync.wait(60.0):
            try:
                _upload_tree(run_dir, o_bucket, o_prefix)
                print(f"[sync] uploaded checkpoint to {output_uri}", flush=True)
            except Exception as exc:
                print(f"[sync] warning: {exc}", flush=True)

    sync_thread = threading.Thread(target=_sync_loop, daemon=True)
    sync_thread.start()

    print(f"[bootstrap] running: {' '.join(cmd)}", flush=True)
    t0 = time.monotonic()
    rc = 1
    try:
        rc = subprocess.call(cmd, cwd=str(workdir), env=env)
    finally:
        stop_sync.set()
        sync_thread.join(timeout=10.0)
        elapsed = time.monotonic() - t0
        print(f"[bootstrap] aeb exited rc={rc} in {elapsed:.1f}s; uploading final outputs to {output_uri}...", flush=True)
        try:
            _upload_tree(run_dir, o_bucket, o_prefix)
            print("[bootstrap] final upload complete", flush=True)
        except Exception as exc:
            print(f"[bootstrap] final upload failed: {exc}", flush=True)
    return rc


if __name__ == "__main__":
    raise SystemExit(main())
