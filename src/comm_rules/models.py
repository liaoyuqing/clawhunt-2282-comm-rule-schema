"""SQLAlchemy 2.0 model for ``comm_rule_item`` (one commission rule line).

The database is the second line of defence, not the first: the write path
(:mod:`comm_rules.service`) validates with JSON Schema plus the rule checks
before it reaches the ORM. Everything declared here restates a constraint the
validator already enforces, so a hand-written INSERT or a future second writer
cannot store a row the application would refuse.

Two constraints - tier starts strictly increasing, discount thresholds strictly
increasing - cannot be written as a CHECK because PostgreSQL forbids a
subquery inside one. The migration installs ``comm_rule_item_guard()`` as a
BEFORE INSERT OR UPDATE trigger instead, and raises with the constraint name in
the message so callers still see ``ck_comm_rule_item_tier_ascending``.
"""

from __future__ import annotations

import uuid
from datetime import datetime

from sqlalchemy import (
    CheckConstraint,
    DateTime,
    Index,
    Integer,
    String,
    func,
    text,
)
from sqlalchemy.dialects.postgresql import JSONB, UUID
from sqlalchemy.orm import DeclarativeBase, Mapped, mapped_column

TIER_FIRST_ZERO_SQL = "((calc -> 'tiers' -> 0 ->> 'from_cents')::int = 0)"

SPLIT_SUM_SQL = """
    ((calc -> 'split' ->> 'owner_bp')::int + (calc -> 'split' ->> 'assist_bp')::int = 10000)
"""

LEASE_RANGE_SQL = """
    ((conditions ->> 'lease_months_min')::int <= (conditions ->> 'lease_months_max')::int)
"""

#: Deposit and pass-through utilities never accrue commission, so the rule line
#: must not be able to configure them at all.
NO_EXCLUDED_FEE_SQL = """
    NOT (conditions ? 'deposit' OR conditions ? 'utility_fee' OR conditions ? 'excluded_fees')
"""


class Base(DeclarativeBase):
    """Declarative base of the module."""


class CommRuleItem(Base):
    """One commission rule line of a rule version.

    Matching reads ``priority`` ascending: the first live line whose
    ``conditions`` match the deal wins. ``item_code`` and ``priority`` are unique
    per version among rows that are not soft-deleted, so a deleted line frees
    both for reuse.
    """

    __tablename__ = "comm_rule_item"

    id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), primary_key=True, default=uuid.uuid4
    )
    org_id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), nullable=False)
    site_id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), nullable=False)
    version_id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), nullable=False)

    item_code: Mapped[str] = mapped_column(String(8), nullable=False)
    priority: Mapped[int] = mapped_column(Integer, nullable=False)
    name: Mapped[str] = mapped_column(String(120), nullable=False)

    conditions: Mapped[dict] = mapped_column(JSONB, nullable=False)
    calc: Mapped[dict] = mapped_column(JSONB, nullable=False)

    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=func.now()
    )
    created_by: Mapped[uuid.UUID | None] = mapped_column(UUID(as_uuid=True))
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=func.now(), onupdate=func.now()
    )
    deleted_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))

    __table_args__ = (
        Index(
            "uq_comm_rule_item_version_code",
            "version_id",
            "item_code",
            unique=True,
            postgresql_where=text("deleted_at IS NULL"),
        ),
        Index(
            "uq_comm_rule_item_version_priority",
            "version_id",
            "priority",
            unique=True,
            postgresql_where=text("deleted_at IS NULL"),
        ),
        Index("ix_comm_rule_item_version", "version_id", "priority"),
        Index("ix_comm_rule_item_org", "org_id"),
        CheckConstraint("priority >= 1 AND priority <= 9999", name="ck_comm_rule_item_priority_range"),
        CheckConstraint("jsonb_typeof(conditions) = 'object'", name="ck_comm_rule_item_conditions_object"),
        CheckConstraint("jsonb_typeof(calc) = 'object'", name="ck_comm_rule_item_calc_object"),
        CheckConstraint("jsonb_array_length(calc -> 'tiers') >= 1", name="ck_comm_rule_item_tiers_present"),
        CheckConstraint(TIER_FIRST_ZERO_SQL, name="ck_comm_rule_item_tier_first_zero"),
        CheckConstraint(SPLIT_SUM_SQL, name="ck_comm_rule_item_split_sum"),
        CheckConstraint(LEASE_RANGE_SQL, name="ck_comm_rule_item_lease_range"),
        CheckConstraint(NO_EXCLUDED_FEE_SQL, name="ck_comm_rule_item_no_excluded_fee"),
    )

    def as_payload(self) -> dict:
        """Return the JSON-shaped body the validator accepts."""
        return {
            "item_code": self.item_code,
            "priority": self.priority,
            "name": self.name,
            "conditions": self.conditions,
            "calc": self.calc,
        }

    def __repr__(self) -> str:  # pragma: no cover - debugging aid
        return f"<CommRuleItem {self.item_code} priority={self.priority}>"

