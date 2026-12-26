import json
from pathlib import Path
from typing import cast

from fastapi import HTTPException, status
from jsonschema import Draft202012Validator
from jsonschema.exceptions import ValidationError
from pydantic import JsonValue
from typing_extensions import TypedDict

from .records import EntityRecord


class ValidationIssue(TypedDict):
    path: str
    message: str


def load_validator(schema_path: Path) -> Draft202012Validator:
    schema = json.loads(schema_path.read_text(encoding="utf-8"))
    Draft202012Validator.check_schema(schema)
    # Format keywords (uri, date-time) are annotations unless a checker is passed.
    return Draft202012Validator(
        schema, format_checker=Draft202012Validator.FORMAT_CHECKER
    )


def _json_path(error: ValidationError) -> str:
    parts = [f"[{p}]" if isinstance(p, int) else f".{p}" for p in error.absolute_path]
    return "$" + "".join(parts)


def validate_record(
    validator: Draft202012Validator, record: JsonValue
) -> list[ValidationIssue]:
    errors = sorted(
        validator.iter_errors(record), key=lambda e: list(map(str, e.absolute_path))
    )
    return [{"path": _json_path(e), "message": e.message} for e in errors]


def require_valid(
    validator: Draft202012Validator, body: JsonValue, at: str = "$"
) -> EntityRecord:
    """Return the body as an EntityRecord, or raise 422 with every schema issue.

    `at` is the JSON path of the record inside the request body, used in issue paths.
    """
    issues = validate_record(validator, body)
    if issues:
        for issue in issues:
            issue["path"] = at + issue["path"][1:]
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_CONTENT, detail=issues)
    # Safe: the body has just passed the entity JSON schema that EntityRecord mirrors.
    return cast(EntityRecord, body)
