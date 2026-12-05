"""create comm_rule_item

Revision ID: 0001_comm_rule_item
Revises:
Create Date: 2026-12-05

Every CHECK here restates a constraint the application already enforces
(see comm_rules.models), so the database refuses the same payloads the write
path refuses. Indexes are partial (deleted_at IS NULL) so a soft-deleted line
frees its item_code and priority for reuse.
"""

from __future__ import annotations

from alembic import op

revision = "0001_comm_rule_item"
down_revision = None
branch_labels = None
depends_on = None

#: A CHECK cannot contain a subquery, so the two constraints that have to walk
#: an array live in a row-level trigger: same refusal, same constraint name in
#: the error, and it also covers UPDATE (a plain CHECK would too, but the walk
#: itself needs PL/pgSQL).
GUARD_FUNCTION = """
CREATE OR REPLACE FUNCTION comm_rule_item_guard() RETURNS trigger
LANGUAGE plpgsql AS $guard$
DECLARE
    prev_start integer := NULL;
    cur_start  integer;
    prev_disc  integer := NULL;
    cur_disc   integer;
    entry      jsonb;
    rate       integer;
BEGIN
    FOR entry IN SELECT value FROM jsonb_array_elements(NEW.calc -> 'tiers') LOOP
        cur_start := (entry ->> 'from_cents')::integer;
        IF prev_start IS NOT NULL AND cur_start <= prev_start THEN
            RAISE EXCEPTION
                'ck_comm_rule_item_tier_ascending: from_cents % is not greater than %',
                cur_start, prev_start
                USING ERRCODE = 'check_violation';
        END IF;
        rate := (entry ->> 'rate_bp')::integer;
        IF rate < 0 OR rate > 3000 THEN
            RAISE EXCEPTION
                'ck_comm_rule_item_tier_rate_range: rate_bp % is outside 0..3000', rate
                USING ERRCODE = 'check_violation';
        END IF;
        prev_start := cur_start;
    END LOOP;

    FOR entry IN SELECT value FROM jsonb_array_elements(NEW.calc -> 'discount_factors') LOOP
        cur_disc := (entry ->> 'max_discount_bp')::integer;
        IF prev_disc IS NOT NULL AND cur_disc <= prev_disc THEN
            RAISE EXCEPTION
                'ck_comm_rule_item_discount_ascending: max_discount_bp % is not greater than %',
                cur_disc, prev_disc
                USING ERRCODE = 'check_violation';
        END IF;
        prev_disc := cur_disc;
    END LOOP;

    RETURN NEW;
END;
$guard$
"""

TIER_FIRST_ZERO = "((calc -> 'tiers' -> 0 ->> 'from_cents')::int = 0)"

SPLIT_SUM = """
    ((calc -> 'split' ->> 'owner_bp')::int + (calc -> 'split' ->> 'assist_bp')::int = 10000)
"""

LEASE_RANGE = """
    ((conditions ->> 'lease_months_min')::int <= (conditions ->> 'lease_months_max')::int)
"""

NO_EXCLUDED_FEE = """
    NOT (conditions ? 'deposit' OR conditions ? 'utility_fee' OR conditions ? 'excluded_fees')
"""

def upgrade() -> None:
    op.execute(GUARD_FUNCTION)
    op.execute(
        """
        CREATE TABLE comm_rule_item (
            id              uuid PRIMARY KEY DEFAULT gen_random_uuid(),
            org_id          uuid        NOT NULL,
            site_id         uuid        NOT NULL,
            version_id      uuid        NOT NULL,
            item_code       varchar(8)  NOT NULL,
            priority        integer     NOT NULL,
            name            varchar(120) NOT NULL,
            conditions      jsonb       NOT NULL,
            calc            jsonb       NOT NULL,
            created_at      timestamptz NOT NULL DEFAULT now(),
            created_by      uuid,
            updated_at      timestamptz NOT NULL DEFAULT now(),
            deleted_at      timestamptz,
            CONSTRAINT ck_comm_rule_item_priority_range
                CHECK (priority >= 1 AND priority <= 9999),
            CONSTRAINT ck_comm_rule_item_conditions_object
                CHECK (jsonb_typeof(conditions) = 'object'),
            CONSTRAINT ck_comm_rule_item_calc_object
                CHECK (jsonb_typeof(calc) = 'object'),
            CONSTRAINT ck_comm_rule_item_tiers_present
                CHECK (jsonb_array_length(calc -> 'tiers') >= 1),
            CONSTRAINT ck_comm_rule_item_tier_first_zero
                CHECK (""" + TIER_FIRST_ZERO + """),
            CONSTRAINT ck_comm_rule_item_split_sum
                CHECK (""" + SPLIT_SUM + """),
            CONSTRAINT ck_comm_rule_item_lease_range
                CHECK (""" + LEASE_RANGE + """),
            CONSTRAINT ck_comm_rule_item_no_excluded_fee
                CHECK (""" + NO_EXCLUDED_FEE + """)
        )
        """
    )
    # The two array-walking constraints, enforced on INSERT and on UPDATE.
    op.execute(
        "CREATE TRIGGER trg_comm_rule_item_guard "
        "BEFORE INSERT OR UPDATE ON comm_rule_item "
        "FOR EACH ROW EXECUTE FUNCTION comm_rule_item_guard()"
    )
    op.execute(
        "CREATE UNIQUE INDEX uq_comm_rule_item_version_code "
        "ON comm_rule_item (version_id, item_code) WHERE deleted_at IS NULL"
    )
    op.execute(
        "CREATE UNIQUE INDEX uq_comm_rule_item_version_priority "
        "ON comm_rule_item (version_id, priority) WHERE deleted_at IS NULL"
    )
    op.execute(
        "CREATE INDEX ix_comm_rule_item_version ON comm_rule_item (version_id, priority)"
    )
    op.execute("CREATE INDEX ix_comm_rule_item_org ON comm_rule_item (org_id)")


def downgrade() -> None:
    op.execute("DROP TABLE IF EXISTS comm_rule_item")
    op.execute("DROP FUNCTION IF EXISTS comm_rule_item_guard()")

