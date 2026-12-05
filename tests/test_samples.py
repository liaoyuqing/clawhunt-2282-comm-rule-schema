"""AC-3: the ten valid and ten invalid samples must validate exactly as declared.

The manifest (tests/samples/manifest.json) is the contract: each case names the
expected machine code and the expected RFC 6901 path, so this test fails if the
validator starts accepting a bad payload, rejecting a good one, or reporting a
different field than the one that is actually wrong.
"""

from __future__ import annotations

from pathlib import Path

import pytest

from comm_rules.validators import validate_rule_item

from support import SAMPLES, load_manifest, load_sample

MANIFEST = load_manifest()


def test_manifest_has_ten_of_each() -> None:
    assert len(MANIFEST["valid"]) == 10
    assert len(MANIFEST["invalid"]) == 10


def test_every_declared_sample_file_exists() -> None:
    for entry in MANIFEST["valid"] + MANIFEST["invalid"]:
        assert (SAMPLES / entry["file"]).is_file(), f"missing sample {entry['file']}"


@pytest.mark.parametrize(
    "entry", MANIFEST["valid"], ids=[Path(e["file"]).stem for e in MANIFEST["valid"]]
)
def test_valid_samples_pass(entry: dict) -> None:
    outcome = validate_rule_item(load_sample(entry["file"]))
    assert outcome.valid is True, [i.as_dict() for i in outcome.issues]
    assert outcome.errors == (), [i.as_dict() for i in outcome.issues]


@pytest.mark.parametrize(
    "entry", MANIFEST["invalid"], ids=[Path(e["file"]).stem for e in MANIFEST["invalid"]]
)
def test_invalid_samples_rejected_with_exact_code_and_path(entry: dict) -> None:
    outcome = validate_rule_item(load_sample(entry["file"]))
    assert outcome.valid is False
    assert entry["code"] in outcome.error_codes, (
        f"expected {entry['code']}, got {outcome.error_codes}"
    )
    assert entry["path"] in outcome.paths, (
        f"expected path {entry['path']}, got {outcome.paths}"
    )


def test_invalid_samples_fail_for_their_declared_reason() -> None:
    """An invalid case must fail for its own reason, not by accident."""
    for entry in MANIFEST["invalid"]:
        outcome = validate_rule_item(load_sample(entry["file"]))
        assert outcome.valid is False, entry["file"]
        assert outcome.has_code(entry["code"]), (
            f"{entry['file']} expected {entry['code']}, got {outcome.error_codes}"
        )


def test_valid_samples_emit_no_error_at_all() -> None:
    for entry in MANIFEST["valid"]:
        outcome = validate_rule_item(load_sample(entry["file"]))
        assert outcome.valid, f"{entry['file']}: {[i.as_dict() for i in outcome.issues]}"


def test_every_invalid_case_carries_at_least_one_issue() -> None:
    for entry in MANIFEST["invalid"]:
        outcome = validate_rule_item(load_sample(entry["file"]))
        assert outcome.issues, entry["file"]
        assert outcome.first_error() is not None, entry["file"]

