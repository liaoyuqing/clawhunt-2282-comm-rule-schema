"""Error types for rule item validation.

Two layers of failure are reported with one shape:

* ``schema`` - a JSON Schema (draft 2020-12) keyword rejected the document.
* ``rule``   - a cross-field business rule that JSON Schema cannot express
  (tier progression, split arithmetic, lease range inversion, uniqueness
  inside one version).

Every issue carries ``path`` as an RFC 6901 JSON Pointer into the payload, plus
a stable machine ``code``. Callers assert on codes and paths, never on prose.
Only ``severity == "error"`` makes a payload invalid; ``warning`` issues are
reported but do not block a write.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any, Iterable

SCHEMA_LAYER = "schema"
RULE_LAYER = "rule"

ERROR = "error"
WARNING = "warning"


@dataclass(frozen=True)
class Issue:
    """One validation failure or warning."""

    code: str
    path: str
    message: str
    layer: str = SCHEMA_LAYER
    severity: str = ERROR
    params: dict[str, Any] = field(default_factory=dict)

    @property
    def is_error(self) -> bool:
        return self.severity == ERROR

    def as_dict(self) -> dict[str, Any]:
        return {
            "code": self.code,
            "path": self.path or "/",
            "message": self.message,
            "layer": self.layer,
            "severity": self.severity,
            "params": dict(self.params),
        }

    def __str__(self) -> str:
        return f"{self.path or '/'}: {self.code}: {self.message}"


@dataclass(frozen=True)
class ValidationOutcome:
    """Result of validating one rule item (or one whole version)."""

    valid: bool
    issues: tuple[Issue, ...] = ()

    @property
    def errors(self) -> tuple[Issue, ...]:
        return tuple(i for i in self.issues if i.is_error)

    @property
    def warnings(self) -> tuple[Issue, ...]:
        return tuple(i for i in self.issues if not i.is_error)

    @property
    def codes(self) -> list[str]:
        return [i.code for i in self.issues]

    @property
    def error_codes(self) -> list[str]:
        return [i.code for i in self.errors]

    @property
    def paths(self) -> list[str]:
        return [i.path or "/" for i in self.issues]

    def has_code(self, code: str) -> bool:
        return any(i.code == code for i in self.issues)

    def first(self) -> Issue | None:
        return self.issues[0] if self.issues else None

    def first_error(self) -> Issue | None:
        return self.errors[0] if self.errors else None

    def as_dict(self) -> dict[str, Any]:
        return {"valid": self.valid, "issues": [i.as_dict() for i in self.issues]}


class RuleItemInvalid(ValueError):
    """Raised by the write path when a rule item payload is rejected."""

    def __init__(self, outcome: ValidationOutcome) -> None:
        self.outcome = outcome
        errors = outcome.errors or outcome.issues
        detail = "; ".join(str(i) for i in errors[:5])
        super().__init__(f"rule item rejected ({len(errors)} error(s)): {detail}")

    @property
    def codes(self) -> list[str]:
        return self.outcome.error_codes

    @property
    def issues(self) -> tuple[Issue, ...]:
        return self.outcome.issues


def collect(issues: Iterable[Issue]) -> ValidationOutcome:
    """Build an outcome, deduplicating on (code, path) and ordering errors first."""
    seen: set[tuple[str, str]] = set()
    kept: list[Issue] = []
    for issue in issues:
        key = (issue.code, issue.path)
        if key in seen:
            continue
        seen.add(key)
        kept.append(issue)
    kept.sort(key=lambda i: (not i.is_error, i.path, i.code))
    return ValidationOutcome(valid=not any(i.is_error for i in kept), issues=tuple(kept))

