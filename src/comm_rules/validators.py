"""Validation of one commission rule line (``comm_rule_item``).

Two passes, one outcome:

1. **Schema pass** - ``schemas/comm_rule_item.schema.json`` (JSON Schema draft
   2020-12) checks everything a single node can decide on its own: types,
   enums, numeric ranges, array bounds, unknown fields, required members.
2. **Rule pass** - the constraints JSON Schema cannot express because they
   span siblings or array positions: the first tier must start at zero, tier
   starts and discount thresholds must strictly increase, ``split`` must sum to
   exactly 10000 bp, the lease window must not be inverted, and inside one
   version ``item_code``/``priority`` must stay unique while condition blocks
   should not overlap.

The rule pass never trusts the payload shape: it re-reads every value
defensively, so a schema failure does not hide the business code the caller is
looking for, and a business failure is still reported when the schema is clean.
Both land in the same :class:`ValidationOutcome`.
"""

from __future__ import annotations

import json
from functools import lru_cache
from pathlib import Path
from typing import Any, Iterable, Mapping, Sequence

from jsonschema import Draft202012Validator

from comm_rules.errors import (
    ERROR,
    RULE_LAYER,
    SCHEMA_LAYER,
    WARNING,
    Issue,
    RuleItemInvalid,
    ValidationOutcome,
    collect,
)

SCHEMA_PATH = Path(__file__).resolve().parent / "schemas" / "comm_rule_item.schema.json"
EXPECTED_SCHEMA_URL = "https://json-schema.org/draft/2020-12/schema"

#: JSON Schema keyword -> stable machine code. Codes are part of the contract:
#: tests and callers assert on codes and paths, never on English prose.
KEYWORD_CODES: dict[str, str] = {
    "required": "required_missing",
    "type": "type_invalid",
    "enum": "enum_invalid",
    "minimum": "range_invalid",
    "maximum": "range_invalid",
    "exclusiveMinimum": "range_invalid",
    "exclusiveMaximum": "range_invalid",
    "minItems": "length_invalid",
    "maxItems": "length_invalid",
    "minLength": "length_invalid",
    "maxLength": "length_invalid",
    "uniqueItems": "duplicate_items",
    "additionalProperties": "unknown_field",
    "pattern": "pattern_invalid",
    "const": "const_mismatch",
    "multipleOf": "multiple_of_invalid",
}


@lru_cache(maxsize=1)
def load_schema() -> dict[str, Any]:
    """Read the shipped JSON Schema document (cached; callers must not mutate)."""
    with SCHEMA_PATH.open("r", encoding="utf-8") as handle:
        return json.load(handle)


@lru_cache(maxsize=1)
def _validator() -> Draft202012Validator:
    document = load_schema()
    assert document.get("$schema") == EXPECTED_SCHEMA_URL, (
        f"schema must declare {EXPECTED_SCHEMA_URL}, got {document.get('$schema')!r}"
    )
    Draft202012Validator.check_schema(document)
    return Draft202012Validator(document)


def schema_version() -> str:
    """The ``$id`` of the shipped schema, for logging and evidence."""
    return str(load_schema().get("$id", ""))


# ---------------------------------------------------------------------------
# helpers
# ---------------------------------------------------------------------------
def pointer(parts: Iterable[Any]) -> str:
    """RFC 6901 JSON Pointer; the empty string addresses the document root."""
    segments = [str(p).replace("~", "~0").replace("/", "~1") for p in parts]
    return "" if not segments else "/" + "/".join(segments)


def _as_int(value: Any) -> int | None:
    """True integers only: booleans are not amounts, numeric strings are not rates."""
    if isinstance(value, bool) or not isinstance(value, int):
        return None
    return value


def _as_mapping(value: Any) -> Mapping[str, Any]:
    return value if isinstance(value, Mapping) else {}


def _as_list(value: Any) -> list[Any]:
    return list(value) if isinstance(value, list) else []


def _jsonable(value: Any) -> Any:
    """Keep ``params`` JSON-safe even when the instance is an odd object."""
    if value is None or isinstance(value, (str, int, float, bool)):
        return value
    if isinstance(value, (list, tuple)):
        return [_jsonable(item) for item in value]
    if isinstance(value, Mapping):
        return {str(k): _jsonable(v) for k, v in value.items()}
    return repr(value)


# ---------------------------------------------------------------------------
# pass 1 - JSON Schema
# ---------------------------------------------------------------------------
def _schema_issues(payload: Any) -> list[Issue]:
    """Translate ``jsonschema`` errors into Issues carrying a pointer and code."""
    issues: list[Issue] = []
    for error in _validator().iter_errors(payload):
        parts = list(error.absolute_path)
        keyword = str(error.validator)
        code = KEYWORD_CODES.get(keyword, "schema_invalid")
        if keyword == "required":
            missing = _quoted(error.message)
            if missing:
                parts = parts + [missing]
        elif keyword == "additionalProperties":
            extra = _quoted(error.message)
            if extra:
                parts = parts + [extra]
        issues.append(
            Issue(
                code=code,
                path=pointer(parts),
                message=error.message,
                layer=SCHEMA_LAYER,
                severity=ERROR,
                params={
                    "keyword": keyword,
                    "expected": _jsonable(error.validator_value),
                    "actual": _jsonable(error.instance),
                },
            )
        )
    return issues


def _quoted(message: str) -> str:
    """Pull the first 'quoted' token out of a jsonschema message.

    The messages are stable in shape across jsonschema 4.x for the keywords
    used here: ``'x' is a required property`` and ``Additional properties are
    not allowed ('x' was unexpected)``.
    """
    text = str(message)
    if "'" not in text:
        return ""
    return text.split("'")[1]


# ---------------------------------------------------------------------------
# pass 2 - cross-field business rules
# ---------------------------------------------------------------------------
def _condition_issues(conditions: Mapping[str, Any]) -> list[Issue]:
    issues: list[Issue] = []
    low = _as_int(conditions.get("lease_months_min"))
    high = _as_int(conditions.get("lease_months_max"))
    if low is not None and high is not None and low > high:
        issues.append(
            Issue(
                code="lease_range_inverted",
                path=pointer(["conditions", "lease_months_max"]),
                message=(
                    f"lease_months_max ({high}) must be greater than or equal to "
                    f"lease_months_min ({low})"
                ),
                layer=RULE_LAYER,
                severity=ERROR,
                params={"lease_months_min": low, "lease_months_max": high},
            )
        )
    selectors = ("deal_types", "space_types", "lead_sources")
    present = [key for key in selectors if isinstance(conditions.get(key), list)]
    if len(present) == len(selectors) and all(not conditions[key] for key in selectors):
        issues.append(
            Issue(
                code="rule_never_matches",
                path=pointer(["conditions"]),
                message=(
                    "deal_types, space_types and lead_sources are all empty, so the line "
                    "can never match a deal"
                ),
                layer=RULE_LAYER,
                severity=ERROR,
                params={},
            )
        )
    return issues


def _tier_issues(tiers: Any) -> list[Issue]:
    issues: list[Issue] = []
    if not isinstance(tiers, list) or not tiers:
        return issues
    first_start = _as_int(_as_mapping(tiers[0]).get("from_cents"))
    if first_start is not None and first_start != 0:
        issues.append(
            Issue(
                code="tier_first_from_cents_zero",
                path=pointer(["calc", "tiers", 0, "from_cents"]),
                message=(
                    f"the first tier must start at from_cents=0 (got {first_start}); "
                    "progressive tiers have to cover every cent from zero"
                ),
                layer=RULE_LAYER,
                severity=ERROR,
                params={"index": 0, "from_cents": first_start, "expected": 0},
            )
        )
    previous: int | None = None
    for index, tier in enumerate(tiers):
        start = _as_int(_as_mapping(tier).get("from_cents"))
        if start is None:
            continue
        if previous is not None and start <= previous:
            issues.append(
                Issue(
                    code="tier_from_cents_not_ascending",
                    path=pointer(["calc", "tiers", index, "from_cents"]),
                    message=(
                        f"tier {index} starts at {start} but the previous tier starts at "
                        f"{previous}; from_cents must strictly increase"
                    ),
                    layer=RULE_LAYER,
                    severity=ERROR,
                    params={"index": index, "from_cents": start, "previous": previous},
                )
            )
        previous = start
    rates = [_as_int(_as_mapping(tier).get("rate_bp")) for tier in tiers]
    if len(rates) > 1 and None not in rates:
        for index in range(1, len(rates)):
            if rates[index] < rates[index - 1]:
                issues.append(
                    Issue(
                        code="tier_rate_decreasing",
                        path=pointer(["calc", "tiers", index, "rate_bp"]),
                        message=(
                            f"tier {index} pays {rates[index]} bp after {rates[index - 1]} bp; "
                            "a progressive schedule must not pay less at a higher tier"
                        ),
                        layer=RULE_LAYER,
                        severity=WARNING,
                        params={"index": index, "rate_bp": rates[index], "previous": rates[index - 1]},
                    )
                )
    return issues


def _discount_issues(factors: Any) -> list[Issue]:
    issues: list[Issue] = []
    if not isinstance(factors, list):
        return issues
    previous: int | None = None
    for index, entry in enumerate(factors):
        threshold = _as_int(_as_mapping(entry).get("max_discount_bp"))
        if threshold is None:
            continue
        if previous is not None and threshold <= previous:
            issues.append(
                Issue(
                    code="discount_threshold_not_ascending",
                    path=pointer(["calc", "discount_factors", index, "max_discount_bp"]),
                    message=(
                        f"entry {index} uses max_discount_bp={threshold} after {previous}; "
                        "max_discount_bp must strictly increase so the discount buckets "
                        "never overlap"
                    ),
                    layer=RULE_LAYER,
                    severity=ERROR,
                    params={"index": index, "max_discount_bp": threshold, "previous": previous},
                )
            )
        previous = threshold
    return issues


def _split_issues(split: Any) -> list[Issue]:
    block = _as_mapping(split)
    owner = _as_int(block.get("owner_bp"))
    assist = _as_int(block.get("assist_bp"))
    if owner is None or assist is None:
        return []
    total = owner + assist
    if total == 10000:
        return []
    return [
        Issue(
            code="split_sum_invalid",
            path=pointer(["calc", "split"]),
            message=f"owner_bp + assist_bp must equal 10000 bp (got {total})",
            layer=RULE_LAYER,
            severity=ERROR,
            params={"owner_bp": owner, "assist_bp": assist, "sum": total, "expected": 10000},
        )
    ]


def _calc_issues(calc: Mapping[str, Any]) -> list[Issue]:
    issues: list[Issue] = []
    issues.extend(_tier_issues(calc.get("tiers")))
    issues.extend(_discount_issues(calc.get("discount_factors")))
    issues.extend(_split_issues(calc.get("split")))
    return issues


# ---------------------------------------------------------------------------
# version-scoped uniqueness and overlap
# ---------------------------------------------------------------------------
def _selectors(conditions: Mapping[str, Any]) -> tuple[frozenset[str], ...]:
    return (
        frozenset(str(v) for v in _as_list(conditions.get("deal_types"))),
        frozenset(str(v) for v in _as_list(conditions.get("space_types"))),
        frozenset(str(v) for v in _as_list(conditions.get("lead_sources"))),
        frozenset(str(v) for v in _as_list(conditions.get("membership_levels"))),
    )


def _lease_range(conditions: Mapping[str, Any]) -> tuple[int, int] | None:
    low = _as_int(conditions.get("lease_months_min"))
    high = _as_int(conditions.get("lease_months_max"))
    if low is None or high is None:
        return None
    return low, high


def conditions_overlap(left: Mapping[str, Any], right: Mapping[str, Any]) -> bool:
    """True when at least one deal could satisfy both condition blocks.

    ``membership_levels`` follows the spec: an empty array means unrestricted,
    so it never narrows the intersection.
    """
    left_sets = _selectors(left)
    right_sets = _selectors(right)
    for index, (a, b) in enumerate(zip(left_sets, right_sets)):
        if index == 3:
            if not a or not b:
                continue
            if not a & b:
                return False
            continue
        if not a & b:
            return False
    left_range = _lease_range(left)
    right_range = _lease_range(right)
    if left_range and right_range:
        return left_range[0] <= right_range[1] and right_range[0] <= left_range[1]
    return True


def _version_issues(
    payload: Mapping[str, Any],
    existing: Sequence[Mapping[str, Any]],
    ignore_index: int | None,
) -> list[Issue]:
    issues: list[Issue] = []
    code = payload.get("item_code")
    priority = _as_int(payload.get("priority"))
    conditions = _as_mapping(payload.get("conditions"))
    for index, other in enumerate(existing):
        if ignore_index is not None and index == ignore_index:
            continue
        if code is not None and other.get("item_code") == code:
            issues.append(
                Issue(
                    code="item_code_duplicate",
                    path=pointer(["item_code"]),
                    message=f"item_code {code!r} already exists in this version",
                    layer=RULE_LAYER,
                    severity=ERROR,
                    params={"item_code": code, "conflict_index": index},
                )
            )
        other_priority = _as_int(other.get("priority"))
        if priority is not None and other_priority == priority:
            issues.append(
                Issue(
                    code="priority_duplicate",
                    path=pointer(["priority"]),
                    message=(
                        f"priority {priority} already exists in this version; "
                        "priorities must be unique so match order is unambiguous"
                    ),
                    layer=RULE_LAYER,
                    severity=ERROR,
                    params={"priority": priority, "conflict_index": index},
                )
            )
        if conditions and conditions_overlap(conditions, _as_mapping(other.get("conditions"))):
            issues.append(
                Issue(
                    code="condition_overlap",
                    path=pointer(["conditions"]),
                    message=(
                        f"this condition block overlaps item {other.get('item_code')!r} "
                        f"(priority {other_priority}); both lines can match the same deal, "
                        "so match order decides the payout"
                    ),
                    layer=RULE_LAYER,
                    severity=WARNING,
                    params={"conflict_index": index, "conflict_item_code": other.get("item_code")},
                )
            )
    return issues


# ---------------------------------------------------------------------------
# public API
# ---------------------------------------------------------------------------
def validate_rule_item(
    payload: Any,
    *,
    existing: Sequence[Mapping[str, Any]] | None = None,
    ignore_index: int | None = None,
) -> ValidationOutcome:
    """Validate one rule line and return every issue found.

    ``existing`` is the sibling set of the same version (other rule lines as
    plain dicts); passing it turns on the version-scoped checks. ``ignore_index``
    skips one element of ``existing`` - normally the row being updated, which
    must not conflict with itself.
    """
    issues: list[Issue] = list(_schema_issues(payload))
    body = _as_mapping(payload)
    issues.extend(_condition_issues(_as_mapping(body.get("conditions"))))
    issues.extend(_calc_issues(_as_mapping(body.get("calc"))))
    if existing:
        issues.extend(_version_issues(body, existing, ignore_index))
    return collect(issues)


def validate_rule_item_or_raise(
    payload: Any,
    *,
    existing: Sequence[Mapping[str, Any]] | None = None,
    ignore_index: int | None = None,
) -> dict[str, Any]:
    """Validate and return ``payload``; raise :class:`RuleItemInvalid` otherwise."""
    outcome = validate_rule_item(payload, existing=existing, ignore_index=ignore_index)
    if not outcome.valid:
        raise RuleItemInvalid(outcome)
    return dict(_as_mapping(payload))


def validate_rule_version(items: Sequence[Any]) -> ValidationOutcome:
    """Validate a whole version: each line, then cross-line uniqueness/overlap.

    Issue paths are prefixed with the element index, so the third line's split
    error reads ``/2/calc/split``.
    """
    issues: list[Issue] = []
    for index, item in enumerate(items):
        prefix = pointer([index])
        for issue in validate_rule_item(item).issues:
            issues.append(
                Issue(
                    code=issue.code,
                    path=prefix + issue.path,
                    message=issue.message,
                    layer=issue.layer,
                    severity=issue.severity,
                    params=issue.params,
                )
            )
    plain = [item for item in items if isinstance(item, Mapping)]
    seen_codes: dict[str, int] = {}
    seen_priorities: dict[int, int] = {}
    for index, item in enumerate(plain):
        code = item.get("item_code")
        priority = _as_int(item.get("priority"))
        if isinstance(code, str):
            if code in seen_codes:
                issues.append(
                    Issue(
                        code="item_code_duplicate",
                        path=pointer([index, "item_code"]),
                        message=(
                            f"item_code {code!r} is used twice in this version "
                            f"(also at index {seen_codes[code]})"
                        ),
                        layer=RULE_LAYER,
                        severity=ERROR,
                        params={"item_code": code, "conflict_index": seen_codes[code]},
                    )
                )
            else:
                seen_codes[code] = index
        if priority is not None:
            if priority in seen_priorities:
                issues.append(
                    Issue(
                        code="priority_duplicate",
                        path=pointer([index, "priority"]),
                        message=(
                            f"priority {priority} is used twice in this version "
                            f"(also at index {seen_priorities[priority]})"
                        ),
                        layer=RULE_LAYER,
                        severity=ERROR,
                        params={"priority": priority, "conflict_index": seen_priorities[priority]},
                    )
                )
            else:
                seen_priorities[priority] = index
    for right in range(len(plain)):
        for left in range(right):
            if conditions_overlap(
                _as_mapping(plain[left].get("conditions")),
                _as_mapping(plain[right].get("conditions")),
            ):
                issues.append(
                    Issue(
                        code="condition_overlap",
                        path=pointer([right, "conditions"]),
                        message=(
                            f"condition block overlaps index {left} "
                            f"(item {plain[left].get('item_code')!r}); both lines can match "
                            "the same deal, priority decides the winner"
                        ),
                        layer=RULE_LAYER,
                        severity=WARNING,
                        params={"conflict_index": left},
                    )
                )
    return collect(issues)

