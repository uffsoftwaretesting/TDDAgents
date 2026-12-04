from __future__ import annotations

from collections.abc import Sequence
from typing import Any

JsonSchema = dict[str, Any]
Property = tuple[JsonSchema, bool]

JSON_SCHEMA_DRAFT = "https://json-schema.org/draft/2020-12/schema"
MAX_SAFE_INTEGER = 9007199254740991


def describe(schema: JsonSchema, text: str) -> JsonSchema:
    return {"description": text, **{key: value for key, value in schema.items() if key != "description"}}


def string(*, min_length: int | None = None, length: int | None = None, pattern: str | None = None,
           url: bool = False) -> JsonSchema:
    schema: JsonSchema = {"type": "string"}
    if min_length is not None:
        schema["minLength"] = min_length
    if length is not None:
        schema["minLength"] = length
        schema["maxLength"] = length
    if url:
        schema["format"] = "uri"
    if pattern is not None:
        schema["pattern"] = pattern
    return schema


def number(*, positive: bool = False, minimum: float | None = None, maximum: float | None = None) -> JsonSchema:
    schema: JsonSchema = {"type": "number"}
    if positive:
        schema["exclusiveMinimum"] = 0
    if minimum is not None:
        schema["minimum"] = minimum
    if maximum is not None:
        schema["maximum"] = maximum
    return schema


def integer(*, positive: bool = False, minimum: int | None = None) -> JsonSchema:
    schema: JsonSchema = {"type": "integer"}
    if positive:
        schema["exclusiveMinimum"] = 0
    else:
        schema["minimum"] = -MAX_SAFE_INTEGER if minimum is None else minimum
    schema["maximum"] = MAX_SAFE_INTEGER
    return schema


def boolean() -> JsonSchema:
    return {"type": "boolean"}


def literal(value: str) -> JsonSchema:
    return {"type": "string", "const": value}


def enum(values: Sequence[str]) -> JsonSchema:
    return {"type": "string", "enum": list(values)}


def array(items: JsonSchema, *, min_items: int | None = None) -> JsonSchema:
    schema: JsonSchema = {} if min_items is None else {"minItems": min_items}
    return {**schema, "type": "array", "items": items}


def record(values: JsonSchema, keys: JsonSchema | None = None) -> JsonSchema:
    return {"type": "object", "propertyNames": keys if keys is not None else string(),
            "additionalProperties": values}


def union(*options: JsonSchema) -> JsonSchema:
    return {"anyOf": list(options)}


def req(schema: JsonSchema) -> Property:
    return schema, True


def opt(schema: JsonSchema) -> Property:
    return schema, False


def obj(properties: dict[str, Property], *, passthrough: bool = False) -> JsonSchema:
    schema: JsonSchema = {"type": "object", "properties": {name: s for name, (s, _) in properties.items()}}
    required = [name for name, (_, is_required) in properties.items() if is_required]
    if required:
        schema["required"] = required
    if passthrough:
        schema["additionalProperties"] = {}
    return schema


def document(schema: JsonSchema) -> JsonSchema:
    return {"$schema": JSON_SCHEMA_DRAFT, **schema}


__all__ = [
    "JSON_SCHEMA_DRAFT",
    "MAX_SAFE_INTEGER",
    "JsonSchema",
    "Property",
    "array",
    "boolean",
    "describe",
    "document",
    "enum",
    "integer",
    "literal",
    "number",
    "obj",
    "opt",
    "record",
    "req",
    "string",
    "union",
]
