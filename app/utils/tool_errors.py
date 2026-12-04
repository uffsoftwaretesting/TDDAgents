from __future__ import annotations

from collections.abc import Iterable, Mapping
from typing import Any

from jsonschema import Draft7Validator
from jsonschema import ValidationError as SchemaValidationError

INPUT_VALIDATION_ERROR = "InputValidationError"


def format_validation_path(path: Iterable[Any]) -> str:
    rendered = ""
    for part in path:
        if isinstance(part, int):
            rendered += f"[{part}]"
        elif rendered:
            rendered += f".{part}"
        else:
            rendered = str(part)
    return rendered


def _missing_property(error: SchemaValidationError) -> str | None:
    if error.validator != "required":
        return None
    message = str(error.message)
    start = message.find("'")
    end = message.find("'", start + 1)
    if start == -1 or end == -1:
        return None
    name = message[start + 1:end]
    parent = format_validation_path(error.absolute_path)
    return f"{parent}.{name}" if parent else name


def describe_error(error: SchemaValidationError) -> str:
    missing = _missing_property(error)
    if missing is not None:
        return f"The required parameter `{missing}` is missing"

    path = format_validation_path(error.absolute_path)
    if error.validator == "additionalProperties":
        return f"An unexpected parameter was provided: {error.message}"
    if error.validator == "type" and path:
        expected = error.validator_value
        expected_name = "|".join(expected) if isinstance(expected, list) else str(expected)
        return (
            f"The parameter `{path}` type is expected as `{expected_name}` "
            f"but provided as `{_type_name(error.instance)}`"
        )
    if path:
        return f"The parameter `{path}` is invalid: {error.message}"
    return str(error.message)


def _type_name(value: Any) -> str:
    if value is None:
        return "null"
    if isinstance(value, bool):
        return "boolean"
    if isinstance(value, int):
        return "integer"
    if isinstance(value, float):
        return "number"
    if isinstance(value, str):
        return "string"
    if isinstance(value, (list, tuple)):
        return "array"
    if isinstance(value, Mapping):
        return "object"
    return type(value).__name__


def format_schema_validation_error(tool_name: str, errors: list[SchemaValidationError]) -> str:
    parts = [describe_error(error) for error in errors]
    noun = "issues" if len(parts) > 1 else "issue"
    return f"{tool_name} failed due to the following {noun}:\n" + "\n".join(parts)


def validate_against_schema(
    tool_name: str, schema: Mapping[str, Any] | None, args: Any
) -> str | None:
    if not schema:
        return None
    try:
        validator = Draft7Validator(dict(schema))
        errors = sorted(validator.iter_errors(args), key=lambda e: list(e.absolute_path))
    except Exception:
        return None
    if not errors:
        return None
    return format_schema_validation_error(tool_name, errors)


__all__ = [
    "INPUT_VALIDATION_ERROR",
    "describe_error",
    "format_schema_validation_error",
    "format_validation_path",
    "validate_against_schema",
]
