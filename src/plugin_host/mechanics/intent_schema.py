"""Restricted JSON-Schema subset for mechanics action parameters (L3c).

A guest describes each action's parameters with a small, closed schema subset
(``intent_schema``): no ``$ref``, no remote resolution, no pattern/format, no
floating-point bounds.  The host validates the schema once when an action is
offered and validates submitted ``params`` against it before any guest call.
Both sides fail closed with stable mechanics diagnostics.
"""

from __future__ import annotations

from collections.abc import Mapping
from typing import Any

from .diagnostics import MechanicsRuntimeError
from .limits import MAX_INPUT_BYTES
from .payload import canonical_json

INTENT_SCHEMA_KEYWORDS = frozenset({
    "type",
    "properties",
    "required",
    "additionalProperties",
    "enum",
    "items",
    "minimum",
    "maximum",
    "minLength",
    "maxLength",
    "minItems",
    "maxItems",
})
INTENT_SCHEMA_TYPES = frozenset({
    "object", "array", "string", "integer", "boolean", "null",
})
MAX_SCHEMA_DEPTH = 8
MAX_SCHEMA_PROPERTIES = 32
MAX_SCHEMA_ENUM = 32
MAX_SCHEMA_REQUIRED = 32
SCHEMA_NAME_RE_LIMIT = 64


def _is_int(value: Any) -> bool:
    return isinstance(value, int) and not isinstance(value, bool)


def _check_schema(schema: Any, *, depth: int) -> None:
    if depth > MAX_SCHEMA_DEPTH:
        raise ValueError("intent_schema exceeds the nesting depth limit")
    if not isinstance(schema, Mapping):
        raise ValueError("intent_schema must be an object")
    unknown = sorted(set(schema) - INTENT_SCHEMA_KEYWORDS)
    if unknown:
        raise ValueError(f"intent_schema has unsupported keywords: {', '.join(unknown)}")
    schema_type = schema.get("type")
    if schema_type is not None:
        if not isinstance(schema_type, str) or schema_type not in INTENT_SCHEMA_TYPES:
            raise ValueError("intent_schema type is not in the restricted set")
    if "properties" in schema:
        if schema_type not in (None, "object"):
            raise ValueError("intent_schema properties require type object")
        properties = schema["properties"]
        if not isinstance(properties, Mapping) or len(properties) > MAX_SCHEMA_PROPERTIES:
            raise ValueError("intent_schema properties must be a bounded object")
        for name, child in properties.items():
            if not isinstance(name, str) or not name or len(name) > SCHEMA_NAME_RE_LIMIT:
                raise ValueError("intent_schema property names must be short strings")
            _check_schema(child, depth=depth + 1)
    if "required" in schema:
        required = schema["required"]
        if (
            not isinstance(required, list)
            or len(required) > MAX_SCHEMA_REQUIRED
            or not all(isinstance(item, str) and item for item in required)
        ):
            raise ValueError("intent_schema required must be a bounded string array")
    if "additionalProperties" in schema:
        if not isinstance(schema["additionalProperties"], bool):
            raise ValueError("intent_schema additionalProperties must be a boolean")
    if "enum" in schema:
        values = schema["enum"]
        if not isinstance(values, list) or not values or len(values) > MAX_SCHEMA_ENUM:
            raise ValueError("intent_schema enum must be a bounded non-empty array")
        for item in values:
            if not (item is None or isinstance(item, (str, bool)) or _is_int(item)):
                raise ValueError("intent_schema enum values must be scalar JSON values")
    if "items" in schema:
        if schema_type not in (None, "array"):
            raise ValueError("intent_schema items require type array")
        _check_schema(schema["items"], depth=depth + 1)
    for key in ("minimum", "maximum", "minLength", "maxLength", "minItems", "maxItems"):
        if key in schema:
            if key in ("minimum", "maximum"):
                if schema_type not in (None, "integer"):
                    raise ValueError(f"intent_schema {key} requires type integer")
                value = schema[key]
                if not _is_int(value) or not -(2**31) <= value <= 2**31 - 1:
                    raise ValueError(f"intent_schema {key} must be a 32-bit signed integer")
                continue
            if key in ("minLength", "maxLength") and schema_type not in (None, "string"):
                raise ValueError(f"intent_schema {key} requires type string")
            if key in ("minItems", "maxItems") and schema_type not in (None, "array"):
                raise ValueError(f"intent_schema {key} requires type array")
            value = schema[key]
            if not _is_int(value) or value < 0:
                raise ValueError(f"intent_schema {key} must be a non-negative integer")
    if "minimum" in schema and "maximum" in schema:
        if int(schema["minimum"]) > int(schema["maximum"]):
            raise ValueError("intent_schema minimum exceeds maximum")
    if "minLength" in schema and "maxLength" in schema:
        if int(schema["minLength"]) > int(schema["maxLength"]):
            raise ValueError("intent_schema minLength exceeds maxLength")
    if "minItems" in schema and "maxItems" in schema:
        if int(schema["minItems"]) > int(schema["maxItems"]):
            raise ValueError("intent_schema minItems exceeds maxItems")


def validate_intent_schema(schema: Any) -> None:
    """Reject an intent schema outside the restricted subset (``ValueError``)."""

    if not isinstance(schema, Mapping):
        raise ValueError("intent_schema must be an object")
    _check_schema(schema, depth=0)
    canonical_json(dict(schema))


def _invalid(detail: str) -> MechanicsRuntimeError:
    return MechanicsRuntimeError("mechanics_payload_invalid", detail)


def _type_matches(schema_type: str, value: Any) -> bool:
    if schema_type == "object":
        return isinstance(value, Mapping)
    if schema_type == "array":
        return isinstance(value, list)
    if schema_type == "string":
        return isinstance(value, str)
    if schema_type == "integer":
        return _is_int(value)
    if schema_type == "boolean":
        return isinstance(value, bool)
    if schema_type == "null":
        return value is None
    return False


def _enum_contains(values: list[Any], value: Any) -> bool:
    for item in values:
        if isinstance(item, bool) != isinstance(value, bool):
            continue
        if type(item) is not type(value) and not (
            _is_int(item) and _is_int(value)
        ):
            continue
        if item == value:
            return True
    return False


def _validate_value(schema: Mapping[str, Any], value: Any, *, path: str) -> None:
    schema_type = schema.get("type")
    if isinstance(schema_type, str) and not _type_matches(schema_type, value):
        raise _invalid(f"params{path} has the wrong type (expected {schema_type})")
    if "enum" in schema and not _enum_contains(list(schema["enum"]), value):
        raise _invalid(f"params{path} is not one of the allowed values")
    if isinstance(value, Mapping):
        properties = schema.get("properties")
        properties = properties if isinstance(properties, Mapping) else {}
        required = schema.get("required")
        if isinstance(required, list):
            for name in required:
                if name not in value:
                    raise _invalid(f"params{path} is missing required field {name}")
        if schema.get("additionalProperties") is False:
            unknown = sorted(str(key) for key in set(value) - set(properties))
            if unknown:
                raise _invalid(f"params{path} has unknown fields: {', '.join(unknown)}")
        for name, child in properties.items():
            if name in value and isinstance(child, Mapping):
                _validate_value(child, value[name], path=f"{path}.{name}")
        return
    if isinstance(value, list):
        items = schema.get("items")
        if isinstance(items, Mapping):
            for index, item in enumerate(value):
                _validate_value(items, item, path=f"{path}[{index}]")
        if "minItems" in schema and len(value) < int(schema["minItems"]):
            raise _invalid(f"params{path} has too few items")
        if "maxItems" in schema and len(value) > int(schema["maxItems"]):
            raise _invalid(f"params{path} has too many items")
        return
    if isinstance(value, str):
        if "minLength" in schema and len(value) < int(schema["minLength"]):
            raise _invalid(f"params{path} is shorter than minLength")
        if "maxLength" in schema and len(value) > int(schema["maxLength"]):
            raise _invalid(f"params{path} is longer than maxLength")
        return
    if _is_int(value):
        if "minimum" in schema and value < int(schema["minimum"]):
            raise _invalid(f"params{path} is below minimum")
        if "maximum" in schema and value > int(schema["maximum"]):
            raise _invalid(f"params{path} is above maximum")


def validate_intent_params(schema: Mapping[str, Any], params: Any) -> None:
    """Validate action ``params`` against a previously validated schema."""

    canonical_json(params, max_bytes=MAX_INPUT_BYTES)
    _validate_value(schema, params, path="")


__all__ = [
    "INTENT_SCHEMA_KEYWORDS",
    "INTENT_SCHEMA_TYPES",
    "MAX_SCHEMA_DEPTH",
    "MAX_SCHEMA_ENUM",
    "MAX_SCHEMA_PROPERTIES",
    "validate_intent_params",
    "validate_intent_schema",
]
