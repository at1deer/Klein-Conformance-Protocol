"""Replay pinned historical TAE scripts and keep evidence outside the source tree."""

from __future__ import annotations

import argparse
import hashlib
import importlib.metadata
import json
import os
import platform
import re
import subprocess
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
RESEARCH = ROOT / "research" / "tae"
TIMING_BEARING = ("tae001_", "tae004_", "tae006_")


def digest(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def package_version(name: str) -> str | None:
    try:
        return importlib.metadata.version(name)
    except importlib.metadata.PackageNotFoundError:
        return None


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--out", required=True, type=Path, help="New output directory")
    parser.add_argument("--timeout", type=int, default=600, help="Seconds per research script")
    args = parser.parse_args()
    if not 1 <= args.timeout <= 3600:
        parser.error("--timeout must be between 1 and 3600 seconds")
    out = args.out.resolve()
    try:
        out.mkdir(parents=True, exist_ok=False)
    except FileExistsError:
        parser.error("output directory already exists; use a new one")
    manifest = json.loads((RESEARCH / "RECOVERY-MANIFEST.json").read_text(encoding="utf-8"))["files"]
    rows = []
    for name, expected in sorted(manifest.items()):
        if not re.fullmatch(r"tae[0-9a-z_]+\.py", name):
            continue
        script = RESEARCH / name
        source_sha = digest(script.read_bytes())
        env = {"PYTHONHASHSEED": "0", "PYTHONIOENCODING": "utf-8"}
        command = [sys.executable, str(script)]
        started = time.monotonic()
        stdout_path, stderr_path = out / (name + ".stdout"), out / (name + ".stderr")
        with stdout_path.open("wb") as stdout, stderr_path.open("wb") as stderr:
            try:
                status = subprocess.run(
                    command, cwd=ROOT, env=os.environ | env, stdout=stdout,
                    stderr=stderr, timeout=args.timeout, check=False,
                ).returncode
            except subprocess.TimeoutExpired:
                status = 124
        stdout_bytes = stdout_path.read_bytes()
        # Normalize transport newlines before checking the exact JSON body hash.
        report = stdout_bytes.replace(b"\r\n", b"\n")
        footer = re.search(rb"\n\nSHA256: ([0-9a-f]{64})\n?\Z", report)
        claimed = footer[1].decode("ascii") if footer else None
        computed = digest(report[:footer.start()]) if footer else None
        target = expected["reported_output_digest"]
        stable = target is not None and not name.startswith(TIMING_BEARING)
        passed = (
            status == 0 and source_sha == expected["source_sha256"]
            and (target is None or (claimed is not None and claimed == computed))
            and (not stable or claimed == target)
        )
        rows.append({
            "suite": name, "command": command, "cwd": str(ROOT), "env": env,
            "exit_code": status, "elapsed_seconds": round(time.monotonic() - started, 3),
            "source_sha256": source_sha, "expected_source_sha256": expected["source_sha256"],
            "stdout_sha256": digest(stdout_bytes), "stderr_sha256": digest(stderr_path.read_bytes()),
            "reported_digest": claimed, "independently_computed_digest": computed,
            "expect_deterministic_match": stable, "pinned_digest": target, "passed": passed,
        })
        print(f"{'PASS' if passed else 'FAIL'} {name}", flush=True)
    git = subprocess.run(
        ["git", "rev-parse", "HEAD"], cwd=ROOT, capture_output=True, check=False, text=True,
    ) if (ROOT / ".git").exists() else None
    result = {
        "scope": "pinned historical research replay; not theorem or hardware verification",
        "commit": git.stdout.strip() if git and git.returncode == 0 else None,
        "python": sys.version, "platform": platform.platform(),
        "dependencies": {k: package_version(k) for k in ("numpy", "pydantic", "networkx", "cryptography")},
        "suites": rows,
    }
    (out / "report.json").write_text(json.dumps(result, indent=2) + "\n", encoding="utf-8")
    return 0 if len(rows) == 11 and all(row["passed"] for row in rows) else 1


if __name__ == "__main__":
    sys.exit(main())
