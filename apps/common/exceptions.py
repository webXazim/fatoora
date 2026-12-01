from __future__ import annotations

from typing import Any


class DomainError(Exception):
    """
    Base application/domain exception.

    Use this for business/domain-layer failures that should carry:
    - a stable machine-readable code
    - a human-readable message
    - optional structured details
    """

    default_code = "domain_error"
    default_message = "A domain error occurred."

    def __init__(
        self,
        message: str | None = None,
        *,
        code: str | None = None,
        details: dict[str, Any] | None = None,
    ) -> None:
        self.message = str(
            message or self.default_message).strip() or self.default_message
        self.code = str(code or self.default_code).strip() or self.default_code
        self.details = details if isinstance(details, dict) else {}
        super().__init__(self.message)

    def __str__(self) -> str:
        return self.message

    def to_dict(self) -> dict[str, Any]:
        payload = {
            "message": self.message,
            "code": self.code,
        }
        if self.details:
            payload["details"] = self.details
        return payload


class ValidationDomainError(DomainError):
    default_code = "validation_error"
    default_message = "Validation failed."


class ModuleNotFoundError(DomainError):
    default_code = "module_not_found"
    default_message = "Requested module was not found."

    def __init__(
        self,
        message: str | None = None,
        *,
        module_code: str | None = None,
        module_path: str | None = None,
        code: str | None = None,
        details: dict[str, Any] | None = None,
    ) -> None:
        merged_details: dict[str, Any] = dict(details or {})
        if module_code:
            merged_details["module_code"] = str(module_code).strip()
        if module_path:
            merged_details["module_path"] = str(module_path).strip()

        super().__init__(
            message=message or self.default_message,
            code=code or self.default_code,
            details=merged_details,
        )
