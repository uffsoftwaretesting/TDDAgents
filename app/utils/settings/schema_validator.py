from __future__ import annotations

import ast
import re
from collections.abc import Iterable, Mapping, Sequence
from functools import cache
from typing import Any

from jsonschema import Draft202012Validator, FormatChecker
from jsonschema import ValidationError as JsonSchemaError

from app.utils.settings.validation import UNDEFINED, SchemaIssue, get_received_type

MCP_ENTRY_EXACTLY_ONE = 'Entry must have exactly one of "serverName", "serverCommand", or "serverUrl"'
PATTERN_MESSAGES: dict[str, str] = {
    "^[a-zA-Z0-9_-]+$": "Server name can only contain letters, numbers, hyphens, and underscores",
}
_MCP_ENTRY_KEYS = ("allowedMcpServers", "deniedMcpServers")
_PERMISSION_RULE_KEYS = ("allow", "deny", "ask")
_MCP_ENTRY_FIELDS = ("serverName", "serverCommand", "serverUrl")
_STRICT_PLUGIN_ONLY = "strictPluginOnlyCustomization"


@cache
def _schema() -> dict[str, Any]:
    from app.utils.settings.types import PLUGIN_SETTINGS_KEYS, settings_json_schema

    schema = settings_json_schema()
    properties = {k: v for k, v in schema["properties"].items() if k not in PLUGIN_SETTINGS_KEYS}
    return {**schema, "properties": properties}


def _is_url(value: Any) -> bool:
    from app.utils.plugins.schemas import is_url

    return not isinstance(value, str) or is_url(value)


_FORMAT_CHECKER = FormatChecker(formats=())
_FORMAT_CHECKER.checks("uri")(_is_url)


@cache
def _validator() -> Draft202012Validator:
    return Draft202012Validator(_schema(), format_checker=_FORMAT_CHECKER)


def _js_type(schema_type: Any, value: Any = None) -> str:
    if isinstance(schema_type, list):
        return " | ".join(_js_type(t, value) for t in schema_type)
    if schema_type == "integer":
        return "int" if isinstance(value, (int, float)) and not isinstance(value, bool) else "number"
    return str(schema_type)


def _js_number(value: float) -> str:
    if value.is_integer() and abs(value) < 1e21:
        return str(int(value))
    return re.sub(r"e([+-])0*(\d)", r"e\1\2", repr(value))


def js_string(value: Any) -> str:
    if isinstance(value, str):
        return value
    if isinstance(value, bool):
        return "true" if value else "false"
    if value is None:
        return "null"
    if isinstance(value, int):
        return str(value)
    if isinstance(value, float):
        return _js_number(value)
    if isinstance(value, list):
        return ",".join("" if item is None else js_string(item) for item in value)
    return "[object Object]"


def _invalid_type(path: tuple[str | int, ...], expected: str, value: Any) -> SchemaIssue:
    return SchemaIssue(code="invalid_type", path=path, expected=expected, input=value,
                       message=f"Invalid input: expected {expected}, received {get_received_type(value)}")


def _missing(path: tuple[str | int, ...], schema: Mapping[str, Any]) -> SchemaIssue:
    if "const" in schema:
        return SchemaIssue(code="invalid_value", path=path, values=(schema["const"],), input=UNDEFINED,
                           message="Invalid input")
    if "enum" in schema:
        return SchemaIssue(code="invalid_value", path=path, values=tuple(schema["enum"]), input=UNDEFINED,
                           message="Invalid option")
    if "type" in schema:
        return _invalid_type(path, _js_type(schema["type"]), UNDEFINED)
    return SchemaIssue(code="invalid_union", path=path, input=UNDEFINED, message="Invalid input")


def _discriminator(branches: Sequence[Any]) -> str | None:
    if not branches or not all(isinstance(b, Mapping) and isinstance(b.get("properties"), Mapping) for b in branches):
        return None
    common = set(branches[0]["properties"])
    for branch in branches[1:]:
        common &= set(branch["properties"])
    for key in sorted(common):
        if all(isinstance(b["properties"][key], Mapping) and "const" in b["properties"][key] for b in branches):
            return str(key)
    return None


def _issues(error: JsonSchemaError) -> list[SchemaIssue]:
    path = tuple(error.absolute_path)
    validator = error.validator
    value = error.instance
    rule: Any = error.validator_value
    if "propertyNames" in error.absolute_schema_path:
        return [SchemaIssue(code="invalid_key", path=(*path, str(value)), input=value,
                            message="Invalid key in record")]
    if validator == "type":
        is_record = isinstance(error.schema, Mapping) and "propertyNames" in error.schema
        return [_invalid_type(path, "record" if is_record else _js_type(rule, value), value)]
    if validator == "format":
        return [SchemaIssue(code="invalid_format", path=path, input=value, message="Invalid URL")]
    if validator == "enum":
        return [SchemaIssue(code="invalid_value", path=path, values=tuple(rule), input=value, message="Invalid option")]
    if validator == "const":
        return [SchemaIssue(code="invalid_value", path=path, values=(rule,), input=value, message="Invalid input")]
    if validator == "required":
        name = ast.literal_eval(error.message.split(" is a required property")[0])
        schema = (error.schema.get("properties") or {}).get(name, {}) if isinstance(error.schema, Mapping) else {}
        return [_missing((*path, name), schema)]
    if validator in ("minItems", "minLength", "exclusiveMinimum", "minimum"):
        return [SchemaIssue(code="too_small", path=path, minimum=rule, input=value, message="Too small")]
    if validator == "maxLength":
        return [SchemaIssue(code="too_big", path=path, input=value,
                            message=f"Too big: expected string to have <={rule} characters")]
    if validator == "maximum":
        is_int = isinstance(error.schema, Mapping) and error.schema.get("type") == "integer"
        bound = f"int to be <{rule}" if is_int else f"number to be <={_js_number(float(rule))}"
        return [SchemaIssue(code="too_big", path=path, input=value, message=f"Too big: expected {bound}")]
    if validator == "pattern":
        pattern = str(rule)
        message = PATTERN_MESSAGES.get(pattern, f"Invalid string: must match pattern /{pattern}/")
        return [SchemaIssue(code="invalid_format", path=path, input=value, message=message)]
    if validator == "anyOf":
        branches = list(rule)
        key = _discriminator(branches)
        if key is not None:
            if not isinstance(value, Mapping):
                return [_invalid_type(path, "object", value)]
            matching = [i for i, b in enumerate(branches) if b["properties"][key]["const"] == value.get(key)]
            if matching:
                inner = [e for e in error.context or () if e.relative_schema_path[0] == matching[0]]
                return [issue for e in inner for issue in _issues(e)]
            return [SchemaIssue(code="invalid_union", path=(*path, key), input=value.get(key, UNDEFINED),
                                message="Invalid input")]
        return [SchemaIssue(code="invalid_union", path=path, input=value, message="Invalid input")]
    return [SchemaIssue(code="custom", path=path, input=value, message=error.message)]


def _split(line: str) -> SchemaIssue:
    where, separator, message = line.partition(": ")
    if not separator:
        return SchemaIssue(code="custom", path=(), message=line)
    return SchemaIssue(code="custom", path=tuple(int(p) if p.isdigit() else p for p in where.split(".") if p),
                       message=message)


def _preprocess(document: Mapping[str, Any]) -> dict[str, Any]:
    from app.utils.settings.types import CATCH_SETTINGS_KEYS, COERCED_STRING_RECORD_KEYS, CUSTOMIZATION_SURFACES

    data = dict(document)
    value = data.get(_STRICT_PLUGIN_ONLY)
    if isinstance(value, list):
        data[_STRICT_PLUGIN_ONLY] = [v for v in value if isinstance(v, str) and v in CUSTOMIZATION_SURFACES]
    for key in COERCED_STRING_RECORD_KEYS:
        if isinstance(data.get(key), dict):
            data[key] = {name: js_string(item) for name, item in data[key].items()}
    properties = _schema()["properties"]
    for key in CATCH_SETTINGS_KEYS:
        if key in data and not _branch_validator(properties[key]).is_valid(data[key]):
            del data[key]
    return data


def _refinements(data: Mapping[str, Any], shape_issues: Iterable[SchemaIssue]) -> list[SchemaIssue]:
    from app.schemas.hooks import hooks_schema_errors
    from app.utils.settings.permission_validation import permission_rule_issue_message, validate_permission_rule
    from app.utils.settings.types import NONNEGATIVE_INTEGER_SETTINGS_KEYS

    paths = [issue.path for issue in shape_issues]
    failed = {path[0] for path in paths if path}
    failed_entries = {path[:2] for path in paths if len(path) >= 2}
    issues: list[SchemaIssue] = []
    permissions = data.get("permissions")
    if isinstance(permissions, Mapping):
        for key in _PERMISSION_RULE_KEYS:
            rules = permissions.get(key)
            if not isinstance(rules, list):
                continue
            for index, rule in enumerate(rules):
                result = validate_permission_rule(rule) if isinstance(rule, str) else None
                if result is not None and not result.valid:
                    issues.append(SchemaIssue(code="custom", path=("permissions", key, index), input=rule,
                                              message=permission_rule_issue_message(result), has_params=True,
                                              params_received=rule))
    for key in NONNEGATIVE_INTEGER_SETTINGS_KEYS:
        value = data.get(key)
        if key not in failed and isinstance(value, (int, float)) and not isinstance(value, bool) and value < 0:
            issues.append(SchemaIssue(code="too_small", path=(key,), minimum=0, input=value,
                                      message="Too small: expected number to be >=0"))
    if "hooks" in data and "hooks" not in failed:
        issues.extend(_split(line) for line in hooks_schema_errors(data["hooks"]))
    for key in _MCP_ENTRY_KEYS:
        entries = data.get(key)
        if (key,) in paths or not isinstance(entries, list):
            continue
        for index, entry in enumerate(entries):
            if (key, index) in failed_entries:
                continue
            if isinstance(entry, Mapping) and sum(f in entry for f in _MCP_ENTRY_FIELDS) != 1:
                issues.append(SchemaIssue(code="custom", path=(key, index), input=entry,
                                          message=MCP_ENTRY_EXACTLY_ONE))
    return issues


_BRANCH_VALIDATORS: dict[int, tuple[Mapping[str, Any], Draft202012Validator]] = {}


def _branch_validator(branch: Mapping[str, Any]) -> Draft202012Validator:
    cached = _BRANCH_VALIDATORS.get(id(branch))
    if cached is None or cached[0] is not branch:
        cached = (branch, Draft202012Validator(branch))
        _BRANCH_VALIDATORS[id(branch)] = cached
    return cached[1]


def strip_unknown_keys(schema: Mapping[str, Any], value: Any) -> Any:
    if "anyOf" in schema:
        for branch in schema["anyOf"]:
            if _branch_validator(branch).is_valid(value):
                return strip_unknown_keys(branch, value)
        return value
    if isinstance(value, dict) and schema.get("type") == "object":
        properties: Mapping[str, Any] = schema.get("properties") or {}
        extra = schema.get("additionalProperties")
        stripped: dict[str, Any] = {}
        for key, item in value.items():
            if key in properties:
                stripped[key] = strip_unknown_keys(properties[key], item)
            elif isinstance(extra, Mapping):
                stripped[key] = strip_unknown_keys(extra, item) if extra else item
        return stripped
    if isinstance(value, list) and isinstance(schema.get("items"), Mapping):
        return [strip_unknown_keys(schema["items"], item) for item in value]
    return value


def safe_parse_settings(document: Any, *, strict: bool = False) -> tuple[dict[str, Any] | None, list[SchemaIssue]]:
    from app.utils.settings.types import STRICT_SETTINGS_KEYS, parse_plugin_settings

    if not isinstance(document, Mapping):
        return None, [_invalid_type((), "object", document)]
    data = _preprocess(document)
    issues = [issue for error in _validator().iter_errors(data) for issue in _issues(error)]
    issues.extend(_refinements(data, issues))
    unrecognized = tuple(str(key) for key in document if key not in STRICT_SETTINGS_KEYS) if strict else ()
    if unrecognized:
        noun = "key" if len(unrecognized) == 1 else "keys"
        issues.append(SchemaIssue(code="unrecognized_keys", path=(), keys=unrecognized, input=document,
                                  message=f"Unrecognized {noun}: " + ", ".join(f'"{k}"' for k in unrecognized)))
    plugin_errors, plugin_keys = parse_plugin_settings(data)
    issues.extend(_split(line) for line in plugin_errors)
    if issues:
        return None, issues
    return {**strip_unknown_keys(_schema(), data), **plugin_keys}, []


__all__ = ["MCP_ENTRY_EXACTLY_ONE", "PATTERN_MESSAGES", "js_string", "safe_parse_settings", "strip_unknown_keys"]
