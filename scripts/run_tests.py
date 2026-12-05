"""Run the suite twice and write the evidence logs.

Usage:

    python scripts/run_tests.py            # both passes
    python scripts/run_tests.py no-pg      # only the database-free pass
    python scripts/run_tests.py pg         # only the PostgreSQL 16 pass

The PostgreSQL pass needs COMM_RULES_PG_URL in the environment. Both passes
write to evidence/ with absolute checkout paths rewritten to `<repo>`, so the
logs stay portable and contain no machine-specific locations.
"""

from __future__ import annotations

import os
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
EVIDENCE = ROOT / "evidence"
PLACEHOLDER = "<repo>"


def scrub(text: str) -> str:
    """Replace every spelling of the checkout path with a stable marker."""
    for raw in {str(ROOT), str(ROOT).replace("\\", "/"), str(ROOT).replace("\\", "\\\\")}:
        text = text.replace(raw, PLACEHOLDER)
    return text


def run(target: str) -> int:
    name = "pytest-pg16.log" if target == "pg" else "pytest-no-pg.log"
    env = dict(os.environ, PYTHONIOENCODING="utf-8")
    proc = subprocess.run(
        [sys.executable, "-m", "pytest", "-v"],
        cwd=str(ROOT),
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
        env=env,
    )
    log = scrub(proc.stdout + proc.stderr)
    EVIDENCE.mkdir(parents=True, exist_ok=True)
    (EVIDENCE / name).write_text(log, encoding="utf-8")
    tail = [line for line in log.splitlines() if line.strip()][-1]
    print(f"{name}: exit={proc.returncode} :: {tail}")
    return proc.returncode


def main(argv: list[str]) -> int:
    targets = argv[1:] or ["no-pg", "pg"]
    worst = 0
    for target in targets:
        if target not in {"no-pg", "pg"}:
            print(f"unknown target: {target}", file=sys.stderr)
            return 2
        if target == "pg" and not os.environ.get("COMM_RULES_PG_URL"):
            print("COMM_RULES_PG_URL is not set; skipping the PostgreSQL pass", file=sys.stderr)
            continue
        worst = max(worst, run(target))
    return worst


if __name__ == "__main__":
    raise SystemExit(main(sys.argv))

