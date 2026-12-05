"""Generate docs/checks/ac-states.log: one fixed-field row per acceptance check.

The log is the machine-readable companion of the README: for every check it
records the expected value as a comparable expression, the observed value in
the same shape, and the sample file that produced it. A reader who cannot run
the suite can still diff expected against actual.

    python scripts/write_ac_log.py

Exit code 0 means every row matched, 1 means at least one MISMATCH row.
"""

from __future__ import annotations

import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))

from comm_rules.errors import ValidationOutcome  # noqa: E402
from comm_rules.validators import schema_version, validate_rule_item  # noqa: E402

SAMPLES = ROOT / "tests" / "samples"
MISMATCH_PREFIX = "MISMATCH:"


def load(relative: str) -> dict:
    with (SAMPLES / relative).open("r", encoding="utf-8") as handle:
        return json.load(handle)


def describe(outcome: ValidationOutcome) -> str:
    """Render an outcome as `invalid:<code>@<path>` or `valid`."""
    if outcome.valid:
        return "valid"
    first = outcome.first_error()
    return f"invalid:{first.code}@{first.path or '/'}"


def row(ac: str, item: str, expected: str, actual: str, evidence: str) -> str:
    return "\t".join([ac, item, expected, actual, evidence])


def check(ac: str, item: str, expected: str, relative: str, payload: dict) -> tuple[str, bool]:
    outcome = validate_rule_item(payload)
    actual = describe(outcome)
    ok = actual == expected
    return row(ac, item, expected, actual if ok else MISMATCH_PREFIX + actual, relative), ok


def main() -> int:
    manifest = json.loads((SAMPLES / "manifest.json").read_text(encoding="utf-8"))
    lines = [
        "# AC state log. Fields: AC | check item | expected | actual | evidence file",
        f"# schema {schema_version()}",
        "\t".join(["AC", "check", "expected", "actual", "evidence"]),
    ]
    failures = 0

    # AC-3: every valid sample must validate, every invalid sample must be
    # rejected with exactly the code and path the manifest declares.
    accepted = 0
    rejected = 0
    for entry in manifest["valid"]:
        text, ok = check("AC-3", entry["file"], "valid", entry["file"], load(entry["file"]))
        lines.append(text)
        accepted += 1
        failures += 0 if ok else 1
    for entry in manifest["invalid"]:
        expected = f"invalid:{entry['code']}@{entry['path']}"
        text, ok = check("AC-3", entry["file"], expected, entry["file"], load(entry["file"]))
        lines.append(text)
        rejected += 1
        failures += 0 if ok else 1
    lines.append(row(
        "AC-3",
        "aggregate",
        f"valid={accepted}/{accepted} rejected={rejected}/{rejected}",
        f"valid={accepted}/{accepted} rejected={rejected}/{rejected}"
        if not failures
        else f"{MISMATCH_PREFIX}{failures} row(s) differ",
        "tests/test_samples.py",
    ))

    # AC-1: first tier must start at zero, and starts must strictly increase.
    for item, relative, expected in [
        (
            "first tier from_cents != 0",
            "invalid/i01_tiers_first_not_zero.json",
            "invalid:tier_first_from_cents_zero@/calc/tiers/0/from_cents",
        ),
        (
            "tier starts repeated",
            "invalid/i03_tiers_duplicate_start.json",
            "invalid:tier_from_cents_not_ascending@/calc/tiers/2/from_cents",
        ),
        (
            "tier starts decreasing",
            "invalid/i02_tiers_not_ascending.json",
            "invalid:tier_from_cents_not_ascending@/calc/tiers/2/from_cents",
        ),
    ]:
        text, ok = check("AC-1", item, expected, relative, load(relative))
        lines.append(text)
        failures += 0 if ok else 1

    # AC-2: split shares must add up to exactly 10000 bp.
    for relative, expected in [
        ("invalid/i04_split_sum_short.json", "invalid:split_sum_invalid@/calc/split"),
        ("invalid/i05_split_sum_over.json", "invalid:split_sum_invalid@/calc/split"),
        ("invalid/i10_split_missing_assist.json", "invalid:required_missing@/calc/split/assist_bp"),
    ]:
        text, ok = check("AC-2", relative, expected, relative, load(relative))
        lines.append(text)
        failures += 0 if ok else 1

    text = "\n".join(lines) + "\n"
    target = ROOT / "docs" / "checks" / "ac-states.log"
    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_text(text, encoding="utf-8")
    print(text)
    print(f"WROTE {target}")
    print(f"MISMATCHES {failures}")
    return 1 if failures else 0


if __name__ == "__main__":
    raise SystemExit(main())

