"""Write path for rule lines: validate, then persist."""

from __future__ import annotations

import uuid
from typing import Any, Mapping, Sequence

from sqlalchemy import select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from comm_rules.errors import Issue, RuleItemInvalid, ValidationOutcome, collect
from comm_rules.models import CommRuleItem
from comm_rules.validators import validate_rule_item


def _live_items(session: Session, version_id: uuid.UUID) -> Sequence[CommRuleItem]:
    stmt = select(CommRuleItem).where(
        CommRuleItem.version_id == version_id,
        CommRuleItem.deleted_at.is_(None),
    ).order_by(CommRuleItem.priority)
    return session.scalars(stmt).all()


def _translate_integrity_error(exc: IntegrityError) -> ValidationOutcome:
    """Map a unique-index violation to the same codes the validator emits."""
    text = str(getattr(exc, "orig", exc))
    if "uq_comm_rule_item_version_code" in text:
        return collect([Issue(
            code="item_code_duplicate",
            path="/item_code",
            message="item_code already exists in this version (unique index)",
            layer="rule",
            params={"source": "db_unique_index"},
        )])
    if "uq_comm_rule_item_version_priority" in text:
        return collect([Issue(
            code="priority_duplicate",
            path="/priority",
            message="priority already exists in this version (unique index)",
            layer="rule",
            params={"source": "db_unique_index"},
        )])
    return collect([Issue(
        code="db_constraint_violated",
        path="/",
        message=text.strip().splitlines()[0] if text.strip() else "constraint violated",
        layer="rule",
        params={"source": "db_check_constraint"},
    )])


def create_rule_item(
    session: Session,
    *,
    org_id: uuid.UUID,
    site_id: uuid.UUID,
    version_id: uuid.UUID,
    payload: Mapping[str, Any],
    created_by: uuid.UUID | None = None,
    check_overlap: bool = True,
) -> CommRuleItem:
    """Validate ``payload`` against the schema and business rules, then insert.

    Raises :class:`RuleItemInvalid` with every issue found; nothing is written
    when any error is present. The database unique indexes and CHECKs stay on
    as a second line of defence and are translated back into the same codes.
    """
    existing = [item.as_payload() for item in _live_items(session, version_id)] if check_overlap else []
    outcome = validate_rule_item(payload, existing=existing)
    if not outcome.valid:
        raise RuleItemInvalid(outcome)

    row = CommRuleItem(
        org_id=org_id,
        site_id=site_id,
        version_id=version_id,
        item_code=payload["item_code"],
        priority=payload["priority"],
        name=payload["name"],
        conditions=payload["conditions"],
        calc=payload["calc"],
        created_by=created_by,
    )
    session.add(row)
    try:
        session.flush()
    except IntegrityError as exc:
        session.rollback()
        raise RuleItemInvalid(_translate_integrity_error(exc)) from exc
    return row


def update_rule_item(
    session: Session,
    item_id: uuid.UUID,
    payload: Mapping[str, Any],
) -> CommRuleItem:
    """Validate ``payload`` against the row's own version, then update in place.

    The row under edit is excluded from the uniqueness/overlap comparison, so a
    no-op save is not reported as a conflict with itself.
    """
    row = session.get(CommRuleItem, item_id)
    if row is None or row.deleted_at is not None:
        raise LookupError(f"rule item {item_id} not found")
    siblings = [item.as_payload() for item in _live_items(session, row.version_id)]
    ignore = next(
        (index for index, item in enumerate(siblings) if item["item_code"] == row.item_code),
        None,
    )
    outcome = validate_rule_item(payload, existing=siblings, ignore_index=ignore)
    if not outcome.valid:
        raise RuleItemInvalid(outcome)
    row.item_code = payload["item_code"]
    row.priority = payload["priority"]
    row.name = payload["name"]
    row.conditions = payload["conditions"]
    row.calc = payload["calc"]
    try:
        session.flush()
    except IntegrityError as exc:
        session.rollback()
        raise RuleItemInvalid(_translate_integrity_error(exc)) from exc
    return row


def soft_delete_rule_item(session: Session, item_id: uuid.UUID) -> None:
    """Soft delete: the row stays, ``deleted_at`` frees its code and priority."""
    from datetime import datetime, timezone

    row = session.get(CommRuleItem, item_id)
    if row is None:
        raise LookupError(f"rule item {item_id} not found")
    row.deleted_at = datetime.now(timezone.utc)
    session.flush()

