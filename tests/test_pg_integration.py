"""Integration against a live PostgreSQL 16 instance (skipped unless configured).

These tests are the ones that prove the migration and the database-level
constraints, not just the Python validator: the same bad payload that the
validator rejects must also be refused by a raw INSERT, and a soft-deleted line
must free its item_code and priority.

Run with COMM_RULES_PG_URL pointing at a PostgreSQL 16 database.
"""

from __future__ import annotations

import json
import uuid

import pytest
from sqlalchemy import text
from sqlalchemy.exc import IntegrityError

from comm_rules.errors import RuleItemInvalid
from comm_rules.models import CommRuleItem
from comm_rules.service import create_rule_item, soft_delete_rule_item, update_rule_item

pytestmark = pytest.mark.pg


def _payload(code="R01", priority=10, **calc_overrides) -> dict:
    calc = {
        "tiers": [
            {"from_cents": 0, "rate_bp": 300},
            {"from_cents": 5000000, "rate_bp": 500},
        ],
        "discount_factors": [{"max_discount_bp": 500, "factor_bp": 10000}],
        "contract_cap_cents": 30000000,
        "split": {"owner_bp": 7000, "assist_bp": 3000},
    }
    calc.update(calc_overrides)
    return {
        "item_code": code,
        "priority": priority,
        "name": f"line {code}",
        "conditions": {
            "deal_types": ["new"],
            "membership_levels": [],
            "space_types": ["private_office"],
            "lease_months_min": 12,
            "lease_months_max": 60,
            "lead_sources": ["self"],
        },
        "calc": calc,
    }


def _insert(session, ids, payload):
    return create_rule_item(
        session,
        org_id=ids["org_id"],
        site_id=ids["site_id"],
        version_id=ids["version_id"],
        payload=payload,
    )


def test_migration_creates_table_with_expected_columns(pg_session) -> None:
    with pg_session.connect() as conn:
        rows = conn.execute(text(
            "select column_name, data_type from information_schema.columns "
            "where table_name = 'comm_rule_item' "
            "and table_schema = current_schema() order by ordinal_position"
        )).all()
    names = [r[0] for r in rows]
    assert names == [
        "id", "org_id", "site_id", "version_id", "item_code", "priority",
        "name", "conditions", "calc", "created_at", "created_by",
        "updated_at", "deleted_at",
    ]
    types = {r[0]: r[1] for r in rows}
    assert types["conditions"] == "jsonb"
    assert types["calc"] == "jsonb"
    assert types["created_at"] == "timestamp with time zone"


def test_migration_registers_expected_check_constraints(pg_session) -> None:
    with pg_session.connect() as conn:
        names = {r[0] for r in conn.execute(text(
            "select conname from pg_constraint where conrelid = 'comm_rule_item'::regclass"
        )).all()}
    for expected in (
        "ck_comm_rule_item_priority_range",
        "ck_comm_rule_item_conditions_object",
        "ck_comm_rule_item_calc_object",
        "ck_comm_rule_item_tiers_present",
        "ck_comm_rule_item_tier_first_zero",
        "ck_comm_rule_item_split_sum",
        "ck_comm_rule_item_lease_range",
        "ck_comm_rule_item_no_excluded_fee",
    ):
        assert expected in names, f"{expected} missing"


def test_migration_registers_the_array_walk_trigger(pg_session) -> None:
    """A CHECK cannot hold a subquery, so ordering is enforced by a trigger."""
    with pg_session.connect() as conn:
        triggers = {r[0] for r in conn.execute(text(
            "select tgname from pg_trigger where tgrelid = 'comm_rule_item'::regclass "
            "and not tgisinternal"
        )).all()}
    assert "trg_comm_rule_item_guard" in triggers


def test_migration_registers_partial_unique_indexes(pg_session) -> None:
    with pg_session.connect() as conn:
        rows = conn.execute(text("select indexname, indexdef from pg_indexes "
                                "where tablename = 'comm_rule_item' "
                                "and schemaname = current_schema()")).all()
    index_defs = {r[0]: r[1] for r in rows}
    assert "uq_comm_rule_item_version_code" in index_defs
    assert "uq_comm_rule_item_version_priority" in index_defs
    assert "deleted_at IS NULL" in index_defs["uq_comm_rule_item_version_code"]
    assert "deleted_at IS NULL" in index_defs["uq_comm_rule_item_version_priority"]


def test_valid_item_persists_and_reads_back(pg_session, ids) -> None:
    from comm_rules.db import session_scope

    with session_scope(pg_session) as session:
        row = _insert(session, ids, _payload())
        item_id = row.id
    with session_scope(pg_session) as session:
        loaded = session.get(CommRuleItem, item_id)
        assert loaded.item_code == "R01"
        assert loaded.calc["tiers"][1]["rate_bp"] == 500
        assert loaded.deleted_at is None


def test_raw_insert_with_nonzero_first_tier_is_refused_by_database(pg_session, ids) -> None:
    """The CHECK must hold even when the validator is bypassed."""
    payload = _payload(tiers=[{"from_cents": 1000, "rate_bp": 300}])
    with pytest.raises(IntegrityError) as caught:
        with pg_session.begin() as conn:
            conn.execute(text(
                "insert into comm_rule_item "
                "(org_id, site_id, version_id, item_code, priority, name, conditions, calc) "
                "values (:org, :site, :ver, :code, :prio, :name, "
                "cast(:cond as jsonb), cast(:calc as jsonb))"
            ), {
                "org": ids["org_id"], "site": ids["site_id"], "ver": ids["version_id"],
                "code": "R90", "prio": 90, "name": "raw",
                "cond": json.dumps(payload["conditions"]),
                "calc": json.dumps(payload["calc"]),
            })
    assert "ck_comm_rule_item_tier_first_zero" in str(caught.value)


def test_raw_insert_with_split_sum_violation_is_refused_by_database(pg_session, ids) -> None:
    payload = _payload(split={"owner_bp": 6000, "assist_bp": 3000})
    with pytest.raises(IntegrityError) as caught:
        with pg_session.begin() as conn:
            conn.execute(text(
                "insert into comm_rule_item "
                "(org_id, site_id, version_id, item_code, priority, name, conditions, calc) "
                "values (:org, :site, :ver, :code, :prio, :name, "
                "cast(:cond as jsonb), cast(:calc as jsonb))"
            ), {
                "org": ids["org_id"], "site": ids["site_id"], "ver": ids["version_id"],
                "code": "R91", "prio": 91, "name": "raw",
                "cond": json.dumps(payload["conditions"]),
                "calc": json.dumps(payload["calc"]),
            })
    assert "ck_comm_rule_item_split_sum" in str(caught.value)


def test_write_path_rejects_before_touching_the_database(pg_session, ids) -> None:
    from comm_rules.db import session_scope

    with session_scope(pg_session) as session:
        with pytest.raises(RuleItemInvalid) as caught:
            _insert(session, ids, _payload(tiers=[{"from_cents": 1, "rate_bp": 300}]))
        assert "tier_first_from_cents_zero" in caught.value.codes
        count = session.execute(text("select count(*) from comm_rule_item")).scalar_one()
    assert count == 0


def test_duplicate_priority_rejected_by_service(pg_session, ids) -> None:
    from comm_rules.db import session_scope

    with session_scope(pg_session) as session:
        _insert(session, ids, _payload("R01", 10))
        with pytest.raises(RuleItemInvalid) as caught:
            _insert(session, ids, _payload("R02", 10))
        assert "priority_duplicate" in caught.value.codes


def test_duplicate_item_code_rejected_by_service(pg_session, ids) -> None:
    from comm_rules.db import session_scope

    with session_scope(pg_session) as session:
        _insert(session, ids, _payload("R01", 10))
        with pytest.raises(RuleItemInvalid) as caught:
            _insert(session, ids, _payload("R01", 11))
        assert "item_code_duplicate" in caught.value.codes


def test_unique_index_holds_when_service_is_bypassed(pg_session, ids) -> None:
    payload = _payload("R01", 10)
    with pg_session.begin() as conn:
        conn.execute(text(
            "insert into comm_rule_item "
            "(org_id, site_id, version_id, item_code, priority, name, conditions, calc) "
            "values (:org, :site, :ver, :code, :prio, :name, "
            "cast(:cond as jsonb), cast(:calc as jsonb))"
        ), {
            "org": ids["org_id"], "site": ids["site_id"], "ver": ids["version_id"],
            "code": "R01", "prio": 10, "name": "first",
            "cond": json.dumps(payload["conditions"]),
            "calc": json.dumps(payload["calc"]),
        })
    with pytest.raises(IntegrityError) as caught:
        with pg_session.begin() as conn:
            conn.execute(text(
                "insert into comm_rule_item "
                "(org_id, site_id, version_id, item_code, priority, name, conditions, calc) "
                "values (:org, :site, :ver, :code, :prio, :name, "
                "cast(:cond as jsonb), cast(:calc as jsonb))"
            ), {
                "org": ids["org_id"], "site": ids["site_id"], "ver": ids["version_id"],
                "code": "R01", "prio": 11, "name": "dup",
                "cond": json.dumps(payload["conditions"]),
                "calc": json.dumps(payload["calc"]),
            })
    assert "uq_comm_rule_item_version_code" in str(caught.value)


def test_soft_delete_frees_code_and_priority(pg_session, ids) -> None:
    from comm_rules.db import session_scope

    with session_scope(pg_session) as session:
        row = _insert(session, ids, _payload("R01", 10))
        item_id = row.id
    with session_scope(pg_session) as session:
        soft_delete_rule_item(session, item_id)
    with session_scope(pg_session) as session:
        replacement = _insert(session, ids, _payload("R01", 10))
        assert replacement.id != item_id


def test_update_excludes_itself_from_uniqueness(pg_session, ids) -> None:
    from comm_rules.db import session_scope

    with session_scope(pg_session) as session:
        row = _insert(session, ids, _payload("R01", 10))
        item_id = row.id
    with session_scope(pg_session) as session:
        updated = update_rule_item(session, item_id, _payload("R01", 10, contract_cap_cents=5000))
        assert updated.calc["contract_cap_cents"] == 5000


def test_update_to_a_taken_priority_is_rejected(pg_session, ids) -> None:
    from comm_rules.db import session_scope

    with session_scope(pg_session) as session:
        first = _insert(session, ids, _payload("R01", 10))
        _insert(session, ids, _payload("R02", 20))
        first_id = first.id
    with session_scope(pg_session) as session:
        with pytest.raises(RuleItemInvalid) as caught:
            update_rule_item(session, first_id, _payload("R01", 20))
        assert "priority_duplicate" in caught.value.codes


def test_versions_are_independent(pg_session, ids) -> None:
    from comm_rules.db import session_scope

    other = dict(ids)
    other["version_id"] = uuid.uuid4()
    with session_scope(pg_session) as session:
        _insert(session, ids, _payload("R01", 10))
        _insert(session, other, _payload("R01", 10))
        total = session.execute(text("select count(*) from comm_rule_item")).scalar_one()
    assert total == 2