"""Engine/session helpers. The URL always comes from the environment."""

from __future__ import annotations

import os
from collections.abc import Iterator
from contextlib import contextmanager

from sqlalchemy import Engine, create_engine
from sqlalchemy.orm import Session, sessionmaker

#: Set COMM_RULES_PG_URL (see README). There is no built-in default on purpose:
#: a wrong default silently writes the wrong database.
ENV_VAR = "COMM_RULES_PG_URL"


def database_url() -> str:
    url = os.environ.get(ENV_VAR)
    if not url:
        raise RuntimeError(
            f"{ENV_VAR} is not set; point it at a PostgreSQL 16 database, "
            "e.g. postgresql+psycopg://<user>:<password>@<host>:<port>/<db>"
        )
    return url


def make_engine(url: str | None = None, *, echo: bool = False) -> Engine:
    return create_engine(url or database_url(), echo=echo, pool_pre_ping=True, future=True)

@contextmanager
def session_scope(engine: Engine) -> Iterator[Session]:
    factory = sessionmaker(bind=engine, expire_on_commit=False, future=True)
    session = factory()
    try:
        yield session
        session.commit()
    except Exception:
        session.rollback()
        raise
    finally:
        session.close()

