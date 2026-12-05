"""Minimal FastAPI surface for the rule-line write path.

The endpoint exists so the write path is exercised exactly as the platform
service will call it (HTTP in, JSON issue list out), and so the tests can prove
422 carries the field paths. It is not a public product API: no auth layer, no
pagination, no version management - those belong to the surrounding service.

Bind a session factory before serving::

    from comm_rules.api import app, install
    install(make_engine())
"""

from __future__ import annotations

import uuid
from typing import Any

from fastapi import FastAPI, HTTPException, Request, status
from pydantic import BaseModel, Field
from sqlalchemy.orm import Session, sessionmaker

from comm_rules.errors import RuleItemInvalid
from comm_rules.service import create_rule_item
from comm_rules.validators import validate_rule_item

app = FastAPI(title="commission rule lines", version="1.0.0")


class RuleItemRequest(BaseModel):
    """The writable columns; org/site/version come from the URL or the header."""

    item_code: str
    priority: int
    name: str
    conditions: dict[str, Any]
    calc: dict[str, Any]


class IssueResponse(BaseModel):
    code: str
    path: str
    message: str
    layer: str
    severity: str


class ValidationResponse(BaseModel):
    valid: bool
    issues: list[IssueResponse] = Field(default_factory=list)


def _payload(body: RuleItemRequest) -> dict[str, Any]:
    return {
        "item_code": body.item_code,
        "priority": body.priority,
        "name": body.name,
        "conditions": body.conditions,
        "calc": body.calc,
    }


def install(engine) -> None:
    """Bind an engine so the create endpoint can open sessions."""
    app.state.session_factory = sessionmaker(bind=engine, expire_on_commit=False, future=True)


def _factory(request: Request) -> sessionmaker:
    factory = getattr(request.app.state, "session_factory", None)
    if factory is None:
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail="no session factory bound; call comm_rules.api.install(engine)",
        )
    return factory


@app.get("/healthz")
def healthz() -> dict[str, str]:
    return {"status": "ok"}


@app.post("/api/v1/comm-rule-items/validate", response_model=ValidationResponse)
def validate_endpoint(body: RuleItemRequest) -> ValidationResponse:
    """Dry-run validation: the same checks as the write path, nothing persisted."""
    outcome = validate_rule_item(_payload(body))
    return ValidationResponse.model_validate(outcome.as_dict())


@app.post(
    "/api/v1/comm-rule-items",
    status_code=status.HTTP_201_CREATED,
    response_model=ValidationResponse,
)
def create_endpoint(
    body: RuleItemRequest,
    request: Request,
    version_id: uuid.UUID,
    org_id: uuid.UUID,
    site_id: uuid.UUID,
) -> ValidationResponse:
    """Write path. A rejected payload returns 422 with the issue list."""
    factory = _factory(request)
    session: Session = factory()
    try:
        row = create_rule_item(
            session,
            org_id=org_id,
            site_id=site_id,
            version_id=version_id,
            payload=_payload(body),
        )
        session.commit()
        return ValidationResponse(valid=True, issues=[])
    except RuleItemInvalid as exc:
        session.rollback()
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
            detail=[issue.as_dict() for issue in exc.issues],
        ) from exc
    finally:
        session.close()

