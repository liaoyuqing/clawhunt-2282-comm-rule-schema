"""Validate one rule-line JSON file and print every issue.

Exit codes: 0 valid, 1 rejected, 2 usage/IO error. The printed lines are the
same shape the API returns, so the CLI doubles as a manual AC check.

    python scripts/validate_sample.py tests/samples/invalid/i01_tiers_first_not_zero.json
"""

from __future__ import annotations

import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))

from comm_rules.validators import schema_version, validate_rule_item  # noqa: E402


def main(argv: list[str]) -> int:
    if len(argv) != 2:
        print("usage: validate_sample.py <payload.json>", file=sys.stderr)
        return 2
    path = Path(argv[1])
    if not path.is_file():
        print(f"no such file: {path}", file=sys.stderr)
        return 2
    payload = json.loads(path.read_text(encoding="utf-8"))
    outcome = validate_rule_item(payload)
    print(f"schema  {schema_version()}")
    print(f"file    {path.as_posix()}")
    print(f"valid   {str(outcome.valid).lower()}")
    for issue in outcome.issues:
        print(
            f"{issue.severity:7s} {issue.layer:6s} {issue.code:32s} "
            f"{issue.path or '/'}"
        )
        print(f"        {issue.message}")
    if not outcome.issues:
        print("no issues")
    return 0 if outcome.valid else 1


if __name__ == "__main__":
    raise SystemExit(main(sys.argv))

