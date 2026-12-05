"""AC-1: the first tier must start at zero and tier starts must strictly increase.

Each failure has to come back with the field path, not a generic "invalid".
"""

from __future__ import annotations

import pytest

from comm_rules.validators import validate_rule_item


def _first_error(outcome):
    assert outcome.first_error() is not None, "expected at least one error"
    return outcome.first_error()


@pytest.mark.parametrize("first_from_cents", [1, 100, 100000, 5000000])
def test_first_tier_not_zero_is_rejected(base_payload, first_from_cents) -> None:
    base_payload["calc"]["tiers"] = [
        {"from_cents": first_from_cents, "rate_bp": 300},
        {"from_cents": first_from_cents + 1000, "rate_bp": 500},
    ]
    outcome = validate_rule_item(base_payload)
    assert outcome.valid is False
    issue = outcome.first_error()
    assert issue.code == "tier_first_from_cents_zero"
    assert issue.path == "/calc/tiers/0/from_cents"
    assert issue.params["expected"] == 0
    assert issue.params["from_cents"] == first_from_cents
    assert issue.layer == "rule"


def test_first_tier_zero_boundary_accepted(base_payload) -> None:
    """Boundary: from_cents == 0 exactly is the only accepted first start."""
    base_payload["calc"]["tiers"] = [{"from_cents": 0, "rate_bp": 0}]
    outcome = validate_rule_item(base_payload)
    assert outcome.valid is True, [i.as_dict() for i in outcome.issues]


def test_negative_first_tier_rejected_by_schema(base_payload) -> None:
    base_payload["calc"]["tiers"] = [{"from_cents": -1, "rate_bp": 300}]
    outcome = validate_rule_item(base_payload)
    assert outcome.valid is False
    assert outcome.has_code("range_invalid")
    assert "/calc/tiers/0/from_cents" in outcome.paths


@pytest.mark.parametrize(
    "tiers",
    [
        [{"from_cents": 0, "rate_bp": 300}, {"from_cents": 0, "rate_bp": 500}],
        [{"from_cents": 0, "rate_bp": 300}, {"from_cents": 900, "rate_bp": 500}, {"from_cents": 900, "rate_bp": 600}],
        [{"from_cents": 0, "rate_bp": 300}, {"from_cents": 5000, "rate_bp": 500}, {"from_cents": 4999, "rate_bp": 600}],
        [{"from_cents": 0, "rate_bp": 300}, {"from_cents": 5000, "rate_bp": 500}, {"from_cents": 1000, "rate_bp": 600}],
    ],
    ids=["duplicate-at-zero", "duplicate-later", "off-by-one-down", "backwards"],
)
def test_non_increasing_tiers_rejected_with_path(base_payload, tiers) -> None:
    base_payload["calc"]["tiers"] = tiers
    outcome = validate_rule_item(base_payload)
    assert outcome.valid is False
    issue = next(i for i in outcome.errors if i.code == "tier_from_cents_not_ascending")
    assert issue.path.startswith("/calc/tiers/")
    assert issue.path.endswith("/from_cents")
    index = int(issue.path.split("/")[3])
    assert index >= 1
    assert issue.params["from_cents"] <= issue.params["previous"]


def test_strictly_increasing_by_one_cent_accepted(base_payload) -> None:
    """Boundary: adjacent tiers may differ by a single cent."""
    base_payload["calc"]["tiers"] = [
        {"from_cents": 0, "rate_bp": 300},
        {"from_cents": 1, "rate_bp": 300},
        {"from_cents": 2, "rate_bp": 300},
    ]
    assert validate_rule_item(base_payload).valid is True


def test_first_tier_error_reported_together_with_ascending_error(base_payload) -> None:
    """Both tier problems surface in one pass, not one per request."""
    base_payload["calc"]["tiers"] = [
        {"from_cents": 5000, "rate_bp": 300},
        {"from_cents": 1000, "rate_bp": 500},
    ]
    outcome = validate_rule_item(base_payload)
    codes = outcome.error_codes
    assert "tier_first_from_cents_zero" in codes
    assert "tier_from_cents_not_ascending" in codes


def test_empty_tiers_rejected(base_payload) -> None:
    base_payload["calc"]["tiers"] = []
    outcome = validate_rule_item(base_payload)
    assert outcome.valid is False
    assert outcome.has_code("length_invalid")
    assert "/calc/tiers" in outcome.paths


@pytest.mark.parametrize("bad_rate", [-1, 3001, 5000])
def test_tier_rate_out_of_range_rejected(base_payload, bad_rate) -> None:
    base_payload["calc"]["tiers"] = [{"from_cents": 0, "rate_bp": bad_rate}]
    outcome = validate_rule_item(base_payload)
    assert outcome.valid is False
    assert "/calc/tiers/0/rate_bp" in outcome.paths


@pytest.mark.parametrize("rate", [0, 3000])
def test_tier_rate_boundaries_accepted(base_payload, rate) -> None:
    base_payload["calc"]["tiers"] = [{"from_cents": 0, "rate_bp": rate}]
    assert validate_rule_item(base_payload).valid is True


def test_missing_rate_reports_field_path(base_payload) -> None:
    base_payload["calc"]["tiers"] = [{"from_cents": 0}]
    outcome = validate_rule_item(base_payload)
    assert outcome.valid is False
    assert outcome.has_code("required_missing")
    assert "/calc/tiers/0/rate_bp" in outcome.paths
