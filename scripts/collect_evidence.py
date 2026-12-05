"""Regenerate evidence/cli-samples.log by running the CLI over every sample.

Keeps the acceptance evidence reproducible with one command instead of a
hand-copied transcript:

    python scripts/collect_evidence.py
"""

from __future__ import annotations

import os
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
CLI = ROOT / "scripts" / "validate_sample.py"
LOG = ROOT / "evidence" / "cli-samples.log"


def main() -> int:
    samples = sorted((ROOT / "tests" / "samples" / "valid").glob("*.json"))
    samples += sorted((ROOT / "tests" / "samples" / "invalid").glob("*.json"))
    lines = [
        "# validate_sample.py over every sample (exit 0 = valid, 1 = rejected)",
        f"# samples: {len(samples)}",
    ]
    rejected = 0
    for path in samples:
        rel = path.relative_to(ROOT).as_posix()
        env = dict(os.environ, PYTHONIOENCODING="utf-8")
        proc = subprocess.run(
            [sys.executable, str(CLI), rel],
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
            env=env,
            cwd=str(ROOT),
        )
        lines.append(f"### {rel}")
        lines.extend((proc.stdout + proc.stderr).rstrip().splitlines())
        lines.append(f"exit={proc.returncode}")
        if proc.returncode == 1:
            rejected += 1
        elif proc.returncode != 0:
            print(f"unexpected exit {proc.returncode} for {rel}", file=sys.stderr)
            return 1
    LOG.parent.mkdir(parents=True, exist_ok=True)
    LOG.write_text("\n".join(lines) + "\n", encoding="utf-8")
    print(f"wrote {LOG.relative_to(ROOT).as_posix()}: {len(samples)} samples, {rejected} rejected")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

