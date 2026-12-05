"""AC-2: ``owner_bp + assist_bp`` must equal exactly 10000 bp."""

from __future__ import annotations

import pytest

from comm_rules.errors import RuleItemInvalid
from comm_rules.validators import validate_rule_item, validate_rule_item_or_raise


@pytest.mark.parametrize(
    "owner, assist, expected_sum",
    [
        (9999, 0, 9999),
        (0, 9999, 9999),
        (5000, 4999, 9999),
        (5001, 5000, 10001),
        (10000, 10000, 20000),
        (6000, 3000, 9000),
    ],
)
def test_split_sum_violation_rejected(base_payload, owner, assist, expected_sum) -> None:
    base_payload["calc"]["split"] = {"owner_bp": owner, "assist_bp": assist}
    outcome = validate_rule_item(base_payload)
    assert outcome.valid is False
    issue = next(i for i in outcome.errors if i.code == "split_sum_invalid")
    assert issue.path == "/calc/split"
    assert issue.params["sum"] == expected_sum
    assert issue.params["expected"] == 10000
    assert issue.layer == "rule"


@pytest.mark.parametrize(
    "owner, assist",
    [(10000, 0), (0, 10000), (7000, 3000), (5000, 5000), (1, 9999), (9999, 1)],
)
def test_split_sum_exact_boundaries_accepted(base_payload, owner, assist) -> None:
    base_payload["calc"]["split"] = {"owner_bp": owner, "assist_bp": assist}
    outcome = validate_rule_item(base_payload)
    assert outcome.valid is True, [i.as_dict() for i in outcome.issues]


@pytest.mark.parametrize(
    "owner, assist",
    [(-1, 9998), (10001, 0), (12000, -2000)],
)
def test_split_component_out_of_range_also_reports_range(base_payload, owner, assist) -> None:
    """A component outside 0..10000 is a range error; the sum check still runs."""
    base_payload["calc"]["split"] = {"owner_bp": owner, "assist_bp": assist}
    outcome = validate_rule_item(base_payload)
    assert outcome.valid is False
    assert outcome.has_code("range_invalid")
    if owner + assist != 10000:
        assert outcome.has_code("split_sum_invalid")


def test_split_missing_field_names_the_missing_member(base_payload) -> None:
    base_payload["calc"]["split"] = {"owner_bp": 7000}
    outcome = validate_rule_item(base_payload)
    assert outcome.valid is False
    assert outcome.has_code("required_missing")
    assert "/calc/split/assist_bp" in outcome.paths


def test_split_unknown_member_rejected(base_payload) -> None:
    base_payload["calc"]["split"] = {"owner_bp": 7000, "assist_bp": 3000, "referee_bp": 0}
    outcome = validate_rule_item(base_payload)
    assert outcome.valid is False
    assert outcome.has_code("unknown_field")
    assert "/calc/split/referee_bp" in outcome.paths


def test_or_raise_carries_the_split_code(base_payload) -> None:
    base_payload["calc"]["split"] = {"owner_bp": 5000, "assist_bp": 4000}
    with pytest.raises(RuleItemInvalid) as caught:
        validate_rule_item_or_raise(base_payload)
    assert "split_sum_invalid" in caught.value.codes
    assert "/calc/split" in [i.path for i in caught.value.issues]
    assert "10000" in str(caught.value)
