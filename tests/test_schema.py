"""The shipped JSON Schema document itself: draft, shape, and single-node rules."""

from __future__ import annotations

import json

import pytest
from jsonschema import Draft202012Validator

from comm_rules.validators import EXPECTED_SCHEMA_URL, load_schema, schema_version, validate_rule_item


def test_schema_declares_draft_2020_12() -> None:
    document = load_schema()
    assert document["$schema"] == "https://json-schema.org/draft/2020-12/schema"
    assert document["$schema"] == EXPECTED_SCHEMA_URL


def test_schema_document_is_valid_against_its_own_meta_schema() -> None:
    Draft202012Validator.check_schema(load_schema())


def test_schema_has_stable_id() -> None:
    assert schema_version().startswith("urn:comm-rules:comm-rule-item:")


def test_schema_rejects_unknown_top_level_field(base_payload) -> None:
    base_payload["unexpected"] = True
    outcome = validate_rule_item(base_payload)
    assert outcome.has_code("unknown_field")
    assert "/unexpected" in outcome.paths


@pytest.mark.parametrize(
    "field",
    ["item_code", "priority", "name", "conditions", "calc"],
)
def test_schema_requires_every_top_level_field(base_payload, field) -> None:
    base_payload.pop(field)
    outcome = validate_rule_item(base_payload)
    assert outcome.valid is False
    assert outcome.has_code("required_missing")
    assert f"/{field}" in outcome.paths


@pytest.mark.parametrize(
    "field, value",
    [
        ("item_code", "r01"),
        ("item_code", "R"),
        ("item_code", "R00001"),
        ("item_code", "R01x"),
    ],
)
def test_item_code_pattern(base_payload, field, value) -> None:
    base_payload[field] = value
    outcome = validate_rule_item(base_payload)
    assert outcome.valid is False
    assert outcome.has_code("pattern_invalid") or outcome.has_code("length_invalid")
    assert "/item_code" in outcome.paths


@pytest.mark.parametrize("code", ["R01", "R1", "ABCD9999", "AB12"])
def test_item_code_accepted_forms(base_payload, code) -> None:
    base_payload["item_code"] = code
    assert validate_rule_item(base_payload).valid is True


def test_name_length_boundary(base_payload) -> None:
    base_payload["name"] = "字" * 30
    assert validate_rule_item(base_payload).valid is True
    base_payload["name"] = "字" * 31
    outcome = validate_rule_item(base_payload)
    assert outcome.valid is False
    assert outcome.has_code("length_invalid")
    assert "/name" in outcome.paths


def test_name_empty_rejected(base_payload) -> None:
    base_payload["name"] = ""
    assert validate_rule_item(base_payload).valid is False


@pytest.mark.parametrize("priority, ok", [(1, True), (9999, True), (0, False), (-1, False), (10000, False)])
def test_priority_bounds(base_payload, priority, ok) -> None:
    base_payload["priority"] = priority
    outcome = validate_rule_item(base_payload)
    assert outcome.valid is ok
    if not ok:
        assert "/priority" in outcome.paths


@pytest.mark.parametrize("value", ["10", True, None, 10.5])
def test_priority_must_be_an_integer(base_payload, value) -> None:
    base_payload["priority"] = value
    outcome = validate_rule_item(base_payload)
    assert outcome.valid is False
    assert "/priority" in outcome.paths


@pytest.mark.parametrize("bad", ["cancelled", "", "NEW"])
def test_deal_types_enum(base_payload, bad) -> None:
    base_payload["conditions"]["deal_types"] = [bad]
    outcome = validate_rule_item(base_payload)
    assert outcome.valid is False
    assert "/conditions/deal_types/0" in outcome.paths


def test_deal_types_must_not_be_empty(base_payload) -> None:
    base_payload["conditions"]["deal_types"] = []
    assert validate_rule_item(base_payload).valid is False


def test_deal_types_must_be_unique(base_payload) -> None:
    base_payload["conditions"]["deal_types"] = ["new", "new"]
    outcome = validate_rule_item(base_payload)
    assert outcome.valid is False
    assert outcome.has_code("duplicate_items")
    assert "/conditions/deal_types" in outcome.paths


def test_membership_levels_may_be_empty(base_payload) -> None:
    base_payload["conditions"]["membership_levels"] = []
    assert validate_rule_item(base_payload).valid is True


@pytest.mark.parametrize("space", ["none", "flex_desk", "fixed_desk", "private_office"])
def test_space_type_enum_values_accepted(base_payload, space) -> None:
    base_payload["conditions"]["space_types"] = [space]
    assert validate_rule_item(base_payload).valid is True


@pytest.mark.parametrize("source", ["self", "public_pool", "referral", "channel", "event", "academy"])
def test_lead_source_enum_values_accepted(base_payload, source) -> None:
    base_payload["conditions"]["lead_sources"] = [source]
    assert validate_rule_item(base_payload).valid is True


@pytest.mark.parametrize("months", [1, 60])
def test_lease_month_endpoints_accepted(base_payload, months) -> None:
    base_payload["conditions"]["lease_months_min"] = months
    base_payload["conditions"]["lease_months_max"] = months
    assert validate_rule_item(base_payload).valid is True


@pytest.mark.parametrize("months", [0, 61, -1])
def test_lease_month_outliers_rejected(base_payload, months) -> None:
    base_payload["conditions"]["lease_months_max"] = 60
    base_payload["conditions"]["lease_months_min"] = months
    outcome = validate_rule_item(base_payload)
    assert outcome.valid is False
    assert "/conditions/lease_months_min" in outcome.paths


def test_contract_cap_null_allowed(base_payload) -> None:
    base_payload["calc"]["contract_cap_cents"] = None
    assert validate_rule_item(base_payload).valid is True


def test_contract_cap_zero_rejected(base_payload) -> None:
    base_payload["calc"]["contract_cap_cents"] = 0
    outcome = validate_rule_item(base_payload)
    assert outcome.valid is False
    assert "/calc/contract_cap_cents" in outcome.paths


@pytest.mark.parametrize("kind", ["deposit", "utility_fee", "excluded_fees"])
def test_excluded_fee_keys_are_not_configurable(base_payload, kind) -> None:
    """Deposit and pass-through utilities never accrue commission."""
    base_payload["conditions"][kind] = True
    outcome = validate_rule_item(base_payload)
    assert outcome.valid is False
    assert outcome.has_code("unknown_field")
    assert f"/conditions/{kind}" in outcome.paths


def test_schema_file_is_plain_json() -> None:
    from comm_rules.validators import SCHEMA_PATH

    document = json.loads(SCHEMA_PATH.read_text(encoding="utf-8"))
    assert document["type"] == "object"
    assert document["additionalProperties"] is False