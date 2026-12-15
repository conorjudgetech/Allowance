from typing import Any

from .schemas import Problem

ERRORS: dict[int | str, dict[str, Any]] = {
    400: {"model": Problem, "description": "Invalid JSON."},
    401: {"model": Problem, "description": "Not signed in, or an invalid key or passkey."},
    403: {"model": Problem, "description": "Not allowed, or a passkey check is needed."},
    404: {"model": Problem, "description": "Not found."},
    409: {"model": Problem, "description": "Refused by the rules or the database."},
    422: {"model": Problem, "description": "Invalid input; `errors` lists each problem."},
    429: {"model": Problem, "description": "Too many requests."},
    502: {"model": Problem, "description": "Azure error; nothing changed."},
    503: {"model": Problem, "description": "A required service is unavailable."},
}


class Refusal(Exception):
    def __init__(
        self,
        status: int,
        code: str,
        message: str,
        errors: list[str] | None = None,
        headers: dict[str, str] | None = None,
    ) -> None:
        super().__init__(message)
        self.status, self.code, self.message = status, code, message
        self.errors, self.headers = errors or [], headers

    def problem(self) -> dict[str, Any]:
        return Problem(code=self.code, message=self.message, errors=self.errors).model_dump()


def not_found(what: str) -> Refusal:
    return Refusal(404, "NOT_FOUND", f"{what[:1].upper()}{what[1:]} not found.")


def refused_by_database(exc: Exception) -> str | None:
    orig = getattr(exc, "orig", None)
    state, words = getattr(orig, "sqlstate", None) or "", getattr(getattr(orig, "diag", None), "message_primary", "")
    if state.startswith(("AL", "23")):
        return str(words or orig)
    return None
