"""Shared fixtures. ``src`` goes on sys.path so tests run from a fresh clone
without an install step."""

from __future__ import annotations

import os
import sys
import uuid
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
SRC = ROOT / "src"
if str(SRC) not in sys.path:
    sys.path.insert(0, str(SRC))
TESTS = Path(__file__).resolve().parent
if str(TESTS) not in sys.path:
    sys.path.insert(0, str(TESTS))


@pytest.fixture()
def base_payload() -> dict:
    """A minimal valid line every test bends exactly one field of."""
    return {
        "item_code": "R01",
        "priority": 10,
        "name": "新签 · 独立办公室 12 个月以上",
        "conditions": {
            "deal_types": ["new"],
            "membership_levels": [],
            "space_types": ["private_office"],
            "lease_months_min": 12,
            "lease_months_max": 60,
            "lead_sources": ["self", "referral"],
        },
        "calc": {
            "tiers": [
                {"from_cents": 0, "rate_bp": 300},
                {"from_cents": 5000000, "rate_bp": 500},
            ],
            "discount_factors": [{"max_discount_bp": 500, "factor_bp": 10000}],
            "contract_cap_cents": 30000000,
            "split": {"owner_bp": 7000, "assist_bp": 3000},
        },
    }


@pytest.fixture()
def ids() -> dict:
    return {
        "org_id": uuid.uuid4(),
        "site_id": uuid.uuid4(),
        "version_id": uuid.uuid4(),
    }


# ---------------------------------------------------------------------------
# PostgreSQL 16 integration fixtures (skipped unless COMM_RULES_PG_URL is set)
# ---------------------------------------------------------------------------
@pytest.fixture(scope="session")
def pg_url() -> str:
    url = os.environ.get("COMM_RULES_PG_URL")
    if not url:
        pytest.skip("COMM_RULES_PG_URL is not set; skipping PostgreSQL 16 tests")
    return url


@pytest.fixture(scope="session")
def pg_engine(pg_url):
    from sqlalchemy import text

    from comm_rules.db import make_engine

    engine = make_engine(pg_url)
    with engine.connect() as conn:
        version = conn.execute(text("select version()")).scalar_one()
    if "PostgreSQL 16" not in version:
        pytest.skip(f"needs PostgreSQL 16, connected to {version.split(',')[0]}")
    return engine


@pytest.fixture()
def pg_version(pg_engine, pg_url, monkeypatch):
    """Run the Alembic migration into a throwaway schema, then drop it.

    Each test gets its own schema, so the CHECK constraints and partial unique
    indexes are exercised on a real, freshly migrated table rather than on a
    SQLite stand-in.
    """
    from alembic import command
    from alembic.config import Config
    from sqlalchemy import text

    schema = f"comm_rules_{uuid.uuid4().hex[:12]}"
    with pg_engine.connect() as conn:
        conn.execute(text(f'CREATE SCHEMA "{schema}"'))
        conn.commit()
    scoped_url = pg_url
    separator = "&" if "?" in scoped_url else "?"
    scoped_url = f"{scoped_url}{separator}options=-csearch_path%3D{schema}"
    config = Config(str(ROOT / "alembic.ini"))
    config.set_main_option("script_location", str(ROOT / "migrations"))
    monkeypatch.setenv("COMM_RULES_PG_URL", scoped_url)
    try:
        command.upgrade(config, "head")
        yield {"schema": schema, "url": scoped_url}
    finally:
        with pg_engine.connect() as conn:
            conn.execute(text(f'DROP SCHEMA "{schema}" CASCADE'))
            conn.commit()


@pytest.fixture()
def pg_session(pg_version):
    from comm_rules.db import make_engine, session_scope

    engine = make_engine(pg_version["url"])
    yield engine
    engine.dispose()

