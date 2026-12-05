"""Version-scoped rules: unique item_code, unique priority, non-overlapping conditions."""

from __future__ import annotations

import pytest

from comm_rules.validators import conditions_overlap, validate_rule_item, validate_rule_version


def _line(code: str, priority: int, **conditions) -> dict:
    base = {
        "deal_types": ["new"],
        "membership_levels": [],
        "space_types": ["flex_desk"],
        "lease_months_min": 12,
        "lease_months_max": 24,
        "lead_sources": ["self"],
    }
    base.update(conditions)
    return {
        "item_code": code,
        "priority": priority,
        "name": f"line {code}",
        "conditions": base,
        "calc": {
            "tiers": [{"from_cents": 0, "rate_bp": 300}],
            "discount_factors": [],
            "contract_cap_cents": None,
            "split": {"owner_bp": 7000, "assist_bp": 3000},
        },
    }


def test_duplicate_item_code_rejected_against_siblings(base_payload) -> None:
    sibling = _line("R01", 99, space_types=["private_office"])
    outcome = validate_rule_item(base_payload, existing=[sibling])
    assert outcome.valid is False
    assert "item_code_duplicate" in outcome.error_codes
    assert "/item_code" in outcome.paths


def test_duplicate_priority_rejected_against_siblings(base_payload) -> None:
    sibling = _line("R99", 10, space_types=["private_office"])
    outcome = validate_rule_item(base_payload, existing=[sibling])
    assert outcome.valid is False
    assert "priority_duplicate" in outcome.error_codes
    assert "/priority" in outcome.paths


def test_ignore_index_lets_a_row_save_itself(base_payload) -> None:
    """Editing an existing line must not collide with its own stored copy."""
    existing = [base_payload]
    conflicted = validate_rule_item(base_payload, existing=existing)
    assert conflicted.has_code("item_code_duplicate")
    clean = validate_rule_item(base_payload, existing=existing, ignore_index=0)
    assert clean.has_code("item_code_duplicate") is False
    assert clean.has_code("priority_duplicate") is False


def test_overlapping_conditions_warn_but_do_not_block(base_payload) -> None:
    sibling = _line("R99", 99, space_types=["private_office"], deal_types=["new"], lead_sources=["self"])
    outcome = validate_rule_item(base_payload, existing=[sibling])
    assert outcome.has_code("condition_overlap")
    assert outcome.valid is True
    warnings = [i for i in outcome.issues if i.code == "condition_overlap"]
    assert warnings and warnings[0].severity == "warning"
    assert warnings[0].path == "/conditions"


@pytest.mark.parametrize(
    "left, right, expected",
    [
        ({"deal_types": ["new"], "space_types": ["flex_desk"], "lead_sources": ["self"]},
         {"deal_types": ["new"], "space_types": ["flex_desk"], "lead_sources": ["self"]}, True),
        ({"deal_types": ["new"], "space_types": ["flex_desk"], "lead_sources": ["self"]},
         {"deal_types": ["renewal"], "space_types": ["flex_desk"], "lead_sources": ["self"]}, False),
        ({"deal_types": ["new"], "space_types": ["flex_desk"], "lead_sources": ["self"]},
         {"deal_types": ["new"], "space_types": ["fixed_desk"], "lead_sources": ["self"]}, False),
        ({"deal_types": ["new"], "space_types": ["flex_desk"], "lead_sources": ["self"]},
         {"deal_types": ["new"], "space_types": ["flex_desk"], "lead_sources": ["channel"]}, False),
        ({"deal_types": ["new"], "membership_levels": [], "space_types": ["flex_desk"], "lead_sources": ["self"]},
         {"deal_types": ["new"], "membership_levels": ["premium"], "space_types": ["flex_desk"], "lead_sources": ["self"]}, True),
        ({"deal_types": ["new"], "space_types": ["flex_desk"], "lead_sources": ["self"], "lease_months_min": 1, "lease_months_max": 12},
         {"deal_types": ["new"], "space_types": ["flex_desk"], "lead_sources": ["self"], "lease_months_min": 12, "lease_months_max": 24}, True),
        ({"deal_types": ["new"], "space_types": ["flex_desk"], "lead_sources": ["self"], "lease_months_min": 1, "lease_months_max": 11},
         {"deal_types": ["new"], "space_types": ["flex_desk"], "lead_sources": ["self"], "lease_months_min": 12, "lease_months_max": 24}, False),
    ],
    ids=["identical", "deal-type-disjoint", "space-disjoint", "source-disjoint",
         "empty-levels-is-unrestricted", "lease-touching-endpoints", "lease-disjoint"],
)
def test_conditions_overlap_matrix(left, right, expected) -> None:
    assert conditions_overlap(left, right) is expected


def test_version_duplicate_code_path_is_indexed() -> None:
    items = [_line("R01", 1), _line("R01", 2, space_types=["none"])]
    outcome = validate_rule_version(items)
    assert outcome.valid is False
    assert "item_code_duplicate" in outcome.error_codes
    assert "/1/item_code" in outcome.paths


def test_version_duplicate_priority_path_is_indexed() -> None:
    items = [_line("R01", 1), _line("R02", 1, space_types=["none"])]
    outcome = validate_rule_version(items)
    assert outcome.valid is False
    assert "priority_duplicate" in outcome.error_codes
    assert "/1/priority" in outcome.paths


def test_version_nested_error_is_prefixed_with_index() -> None:
    items = [_line("R01", 1), _line("R02", 2, space_types=["none"])]
    items[1]["calc"]["split"] = {"owner_bp": 5000, "assist_bp": 4000}
    outcome = validate_rule_version(items)
    assert outcome.valid is False
    assert "/1/calc/split" in outcome.paths


def test_version_clean_set_is_valid() -> None:
    items = [
        _line("R01", 1, space_types=["flex_desk"]),
        _line("R02", 2, space_types=["private_office"]),
        _line("R03", 3, space_types=["none"], deal_types=["renewal"]),
    ]
    outcome = validate_rule_version(items)
    assert outcome.valid is True, [i.as_dict() for i in outcome.issues]


def test_version_overlap_is_warning_only() -> None:
    items = [_line("R01", 1), _line("R02", 2)]
    outcome = validate_rule_version(items)
    assert outcome.valid is True
    assert outcome.has_code("condition_overlap")
    assert all(i.severity == "warning" for i in outcome.issues if i.code == "condition_overlap")

