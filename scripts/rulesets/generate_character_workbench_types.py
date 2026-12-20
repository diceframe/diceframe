"""Generate or verify the frontend-v3 TypeScript types of the workbench contract.

The frozen JSON schema returned by ``contract_schema()`` is the single source of
truth: ``--write`` regenerates
``frontend-v3/src/features/rulesets/workbench/types.gen.ts``, ``--check``
compares the rendered TypeScript against that file without writing and exits
non-zero when they drift, and no flag prints the rendered TypeScript to stdout.

The renderer is fail-closed: any JSON-Schema keyword outside the small supported
set (``type``, ``properties``, ``required``, ``items``, ``additionalProperties``,
``enum``, ``const``, ``anyOf``, ``$ref``, ``$defs`` plus the metadata keys
``title`` and ``default``) raises ``ValueError`` instead of degrading to
``unknown``. Conflicting ``$defs`` definitions raise as well. The generic
``WorkbenchSuccess<T>`` envelope always serializes its discriminant
(``ok``) and ``contract_version`` fields, so they are emitted as required.
"""

from __future__ import annotations

import argparse
import difflib
import json
import re
import sys
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parents[2]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from src.rulesets.dnd2024.character.authoring.contracts import contract_schema  # noqa: E402

DEFAULT_OUTPUT_PATH = (
    ROOT
    / "frontend-v3"
    / "src"
    / "features"
    / "rulesets"
    / "workbench"
    / "types.gen.ts"
)

GENERIC_MODELS: dict[str, tuple[str, str]] = {"WorkbenchSuccess": ("result", "T")}

METADATA_KEYS = frozenset({"title", "default"})
STRUCTURAL_KEYS = frozenset(
    {
        "type",
        "properties",
        "required",
        "items",
        "additionalProperties",
        "enum",
        "const",
        "anyOf",
        "$ref",
        "$defs",
    }
)
ALLOWED_KEYS = METADATA_KEYS | STRUCTURAL_KEYS

IDENTIFIER_RE = re.compile(r"^[A-Za-z_$][A-Za-z0-9_$]*$")


def _normalized(value: Any) -> str:
    return json.dumps(value, sort_keys=True, ensure_ascii=False, separators=(",", ":"))


def _literal(value: Any, *, path: str) -> str:
    if value is True:
        return "true"
    if value is False:
        return "false"
    if value is None:
        return "null"
    if isinstance(value, (int, float)) and not isinstance(value, bool):
        return json.dumps(value)
    if isinstance(value, str):
        escaped = value.replace("\\", "\\\\").replace("'", "\\'")
        return f"'{escaped}'"
    raise ValueError(f"unsupported literal value at {path}: {value!r}")


def _union(parts: list[str]) -> str:
    seen: list[str] = []
    for part in parts:
        if part not in seen:
            seen.append(part)
    return " | ".join(seen)


def _property_key(name: str) -> str:
    if IDENTIFIER_RE.match(name):
        return name
    return json.dumps(name, ensure_ascii=False)


def _array_type(item_type: str) -> str:
    if " | " in item_type or " & " in item_type or item_type.startswith("{"):
        return f"({item_type})[]"
    return f"{item_type}[]"


def _render_object(node: dict[str, Any], *, path: str) -> str:
    properties = node.get("properties")
    if properties is None:
        properties = {}
    if not isinstance(properties, dict):
        raise ValueError(f"properties must be an object at {path}")

    required = node.get("required")
    if required is None:
        required = []
    if not isinstance(required, list) or any(not isinstance(name, str) for name in required):
        raise ValueError(f"required must be a list of strings at {path}")
    missing = [name for name in required if name not in properties]
    if missing:
        raise ValueError(f"required fields not in properties at {path}: {missing}")

    extra = ""
    additional = node.get("additionalProperties")
    if additional is True:
        extra = "Record<string, unknown>"
    elif isinstance(additional, dict):
        extra = f"Record<string, {_render_node(additional, path=f'{path}/additionalProperties')}>"
    elif additional is False:
        if not properties:
            return "Record<string, never>"
    elif additional is not None:
        raise ValueError(f"unsupported additionalProperties at {path}")

    if not properties:
        return extra or "Record<string, unknown>"

    required_set = set(required)
    fields = []
    for name, child in properties.items():
        child_type = _render_node(child, path=f"{path}/{name}")
        optional = "" if name in required_set else "?"
        fields.append(f"{_property_key(name)}{optional}: {child_type}")
    body = "{ " + "; ".join(fields) + " }"
    if extra:
        return f"{body} & {extra}"
    return body


def _render_node(node: Any, *, path: str) -> str:
    if not isinstance(node, dict):
        raise ValueError(f"schema node must be an object at {path}")
    for key in node:
        if key not in ALLOWED_KEYS:
            raise ValueError(f"unsupported JSON schema keyword {key!r} at {path}")

    if "$ref" in node:
        ref = node["$ref"]
        extra_keys = sorted(set(node) - {"$ref", *METADATA_KEYS})
        if extra_keys:
            raise ValueError(f"$ref cannot be combined with {extra_keys} at {path}")
        if not isinstance(ref, str) or not ref.startswith("#/$defs/"):
            raise ValueError(f"unsupported $ref {ref!r} at {path}")
        name = ref[len("#/$defs/"):]
        if not IDENTIFIER_RE.match(name):
            raise ValueError(f"unsupported $ref name {name!r} at {path}")
        return name

    if "anyOf" in node:
        branches = node["anyOf"]
        extra_keys = sorted(set(node) - {"anyOf", *METADATA_KEYS})
        if extra_keys:
            raise ValueError(f"anyOf cannot be combined with {extra_keys} at {path}")
        if not isinstance(branches, list) or not branches:
            raise ValueError(f"anyOf must be a non-empty list at {path}")
        parts = [
            _render_node(branch, path=f"{path}/anyOf[{index}]")
            for index, branch in enumerate(branches)
        ]
        return _union(parts)

    if "const" in node:
        return _literal(node["const"], path=f"{path}/const")

    if "enum" in node:
        members = node["enum"]
        if not isinstance(members, list) or not members:
            raise ValueError(f"enum must be a non-empty list at {path}")
        return _union([_literal(member, path=f"{path}/enum") for member in members])

    if "items" in node and node.get("type") != "array":
        raise ValueError(f"items requires type 'array' at {path}")

    node_type = node.get("type")
    if node_type is None:
        structural = sorted(set(node) - METADATA_KEYS - {"$defs"})
        if structural:
            raise ValueError(f"schema node without type at {path}")
        return "unknown"
    if not isinstance(node_type, str):
        raise ValueError(f"type must be a string at {path}")

    if node_type == "string":
        return "string"
    if node_type in ("integer", "number"):
        return "number"
    if node_type == "boolean":
        return "boolean"
    if node_type == "null":
        return "null"
    if node_type == "array":
        items = node.get("items")
        if items is None:
            return "unknown[]"
        return _array_type(_render_node(items, path=f"{path}/items"))
    if node_type == "object":
        return _render_object(node, path=path)
    raise ValueError(f"unsupported schema type {node_type!r} at {path}")


def _collect_defs(models: dict[str, Any]) -> dict[str, Any]:
    defs: dict[str, Any] = {}
    for model_name in sorted(models):
        model = models[model_name]
        if not isinstance(model, dict):
            raise ValueError(f"model {model_name} must be an object")
        local = model.get("$defs")
        if local is None:
            continue
        if not isinstance(local, dict):
            raise ValueError(f"$defs must be an object at {model_name}")
        for def_name, definition in local.items():
            if def_name in defs:
                if _normalized(defs[def_name]) != _normalized(definition):
                    raise ValueError(f"conflicting $defs definition for {def_name}")
                continue
            defs[def_name] = definition
    return defs


def _render_interface(
    name: str,
    node: dict[str, Any],
    *,
    path: str,
) -> list[str]:
    properties = node.get("properties")
    if not isinstance(properties, dict):
        raise ValueError(f"model {name} must declare object properties")
    required = node.get("required")
    if required is None:
        required = []
    if not isinstance(required, list) or any(not isinstance(item, str) for item in required):
        raise ValueError(f"required must be a list of strings at {path}")
    missing = [item for item in required if item not in properties]
    if missing:
        raise ValueError(f"required fields not in properties at {path}: {missing}")

    generic = GENERIC_MODELS.get(name)
    generic_field: str | None = None
    if generic is not None:
        generic_field, _type_param = generic
        if generic_field not in properties:
            raise ValueError(f"generic model {name} lacks field {generic_field}")

    if node.get("additionalProperties") not in (False, None):
        raise ValueError(f"generic/model interface {name} must be closed at {path}")

    header = f"export interface {name}<T = unknown> {{" if generic else f"export interface {name} {{"
    lines = [header]
    for field_name, child in properties.items():
        if generic and field_name == generic_field:
            field_type = "T"
        else:
            field_type = _render_node(child, path=f"{path}/{field_name}")
        if generic:
            optional = ""
        else:
            optional = "" if field_name in required else "?"
        lines.append(f"  {_property_key(field_name)}{optional}: {field_type}")
    lines.append("}")
    return lines


def _render_type_alias(name: str, node: dict[str, Any], *, path: str) -> list[str]:
    return [f"export type {name} = {_render_node(node, path=path)}"]


def _render_named_model(name: str, node: Any, *, path: str) -> list[str]:
    if not isinstance(node, dict):
        raise ValueError(f"model {name} must be an object")
    body = {key: value for key, value in node.items() if key != "$defs"}
    if body.get("type") == "object" and "properties" in body:
        return _render_interface(name, body, path=path)
    return _render_type_alias(name, body, path=path)


def _render_literal_union(name: str, values: Any, *, path: str) -> str:
    if not isinstance(values, list) or not values:
        raise ValueError(f"{path} must be a non-empty list")
    literals = [_literal(value, path=f"{path}[{index}]") for index, value in enumerate(values)]
    return f"export type {name} = {_union(literals)}"


def render_types(schema: dict[str, Any] | None = None) -> str:
    """Deterministic TypeScript declarations for the workbench contract schema."""

    payload = contract_schema() if schema is None else schema
    if not isinstance(payload, dict):
        raise ValueError("schema must be an object")

    version = payload.get("contract_version")
    if not isinstance(version, int) or isinstance(version, bool):
        raise ValueError("contract_version must be an integer")
    enums = payload.get("enums")
    if not isinstance(enums, dict):
        raise ValueError("enums must be an object")
    error_codes = payload.get("error_codes")
    if not isinstance(error_codes, dict):
        raise ValueError("error_codes must be an object")
    issue_codes = payload.get("issue_codes")
    if not isinstance(issue_codes, list):
        raise ValueError("issue_codes must be a list")
    plan_affecting = payload.get("plan_affecting_fields")
    if not isinstance(plan_affecting, list):
        raise ValueError("plan_affecting_fields must be a list")
    models = payload.get("models")
    if not isinstance(models, dict):
        raise ValueError("models must be an object")

    for name in enums:
        if not isinstance(name, str) or not IDENTIFIER_RE.match(name):
            raise ValueError(f"unsupported enum name {name!r}")
    for name in models:
        if not isinstance(name, str) or not IDENTIFIER_RE.match(name):
            raise ValueError(f"unsupported model name {name!r}")

    generated_names = {"WorkbenchErrorCode", "IssueCode", "PlanAffectingField"}
    for name in generated_names:
        if name in enums or name in models:
            raise ValueError(f"generated type name {name} collides with schema names")

    defs = _collect_defs(models)
    for def_name, definition in defs.items():
        if not isinstance(def_name, str) or not IDENTIFIER_RE.match(def_name):
            raise ValueError(f"unsupported $defs name {def_name!r}")
        if def_name in enums:
            if not isinstance(definition, dict) or definition.get("enum") != enums[def_name]:
                raise ValueError(f"conflicting $defs definition for enum {def_name}")
        if def_name in models:
            model_body = {key: value for key, value in models[def_name].items() if key != "$defs"}
            if _normalized(definition) != _normalized(model_body):
                raise ValueError(f"conflicting $defs definition for model {def_name}")

    blocks: list[str] = []
    blocks.append(
        "// AUTO-GENERATED by scripts/rulesets/generate_character_workbench_types.py. Do not edit.\n"
        "// Source: contract_schema() in src/rulesets/dnd2024/character/authoring/contracts.py "
        f"(contract_version {version})."
    )
    blocks.append(f"export const WORKBENCH_CONTRACT_VERSION = {version} as const")

    blocks.append(
        _render_literal_union(
            "WorkbenchErrorCode",
            sorted(error_codes),
            path="error_codes",
        )
    )
    blocks.append(_render_literal_union("IssueCode", issue_codes, path="issue_codes"))
    blocks.append(
        _render_literal_union(
            "PlanAffectingField",
            plan_affecting,
            path="plan_affecting_fields",
        )
    )

    for enum_name in sorted(enums):
        blocks.append(
            _render_literal_union(
                enum_name,
                enums[enum_name],
                path=f"enums/{enum_name}",
            )
        )

    for model_name in sorted(models):
        blocks.append(
            "\n".join(
                _render_named_model(
                    model_name,
                    models[model_name],
                    path=f"models/{model_name}",
                )
            )
        )

    extra_defs = sorted(set(defs) - set(enums) - set(models))
    for def_name in extra_defs:
        blocks.append(
            "\n".join(
                _render_named_model(
                    def_name,
                    defs[def_name],
                    path=f"$defs/{def_name}",
                )
            )
        )

    return "\n\n".join(blocks) + "\n"


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        description="Generate or check the character workbench TypeScript contract types.",
    )
    mode = parser.add_mutually_exclusive_group()
    mode.add_argument(
        "--check",
        action="store_true",
        help="compare against the checked-in types file and exit 1 when it differs",
    )
    mode.add_argument(
        "--write",
        action="store_true",
        help="write the generated types to the output path",
    )
    parser.add_argument("--path", type=Path, default=DEFAULT_OUTPUT_PATH)
    args = parser.parse_args(argv)

    rendered = render_types()
    if args.write:
        args.path.parent.mkdir(parents=True, exist_ok=True)
        args.path.write_text(rendered, encoding="utf-8", newline="\n")
        sys.stdout.write(f"wrote {args.path}\n")
        return 0
    if args.check:
        current = (
            args.path.read_text(encoding="utf-8")
            if args.path.exists()
            else ""
        )
        if current == rendered:
            return 0
        diff = difflib.unified_diff(
            current.splitlines(keepends=True),
            rendered.splitlines(keepends=True),
            fromfile=str(args.path),
            tofile="render_types(contract_schema())",
        )
        sys.stdout.writelines(diff)
        return 1
    sys.stdout.write(rendered)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
