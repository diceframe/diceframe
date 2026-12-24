"""L2: author-defined content kinds (declarations, records, refs, registry).

Pure structural layer: author top-level shapes, one JSON object per file,
fail-closed blockers, pack-scoped refs and a local kind-contract registry.
Nothing here executes code or widens the global closed vocabularies.
"""

from __future__ import annotations

import ast
import json
import sys
from pathlib import Path
from typing import Any

import pytest

from src.content_modules import custom_kinds
from src.content_modules import kind_contracts as neutral
from src.content_modules.custom_kinds import (
    CONTRIBUTION_FIELDS,
    MAX_ENUM_VALUE_CHARS,
    MAX_ENUM_VALUES,
    MAX_KEYS,
    MAX_RECORDS_PER_KIND,
    MAX_RECORD_BYTES,
    MAX_REF_FIELDS,
    ContentKindDeclaration,
    ContentKindError,
    build_pack_kind_contracts,
    normalize_relative_content_directory,
    pack_owner_runtime,
    parse_content_contributions,
    validate_content_contribution,
    validate_custom_record,
)
from src.content_modules.kind_contracts import (
    KindContract,
    KindContractRegistry,
    registered_kind_contracts,
)
from src.content_modules.refs import (
    CONTENT_KINDS,
    CONTENT_KIND_REGISTRY,
    PACK_KIND_OWNER_PREFIX,
    RESERVED_CUSTOM_KIND_NAMES,
    ContentRefError,
    is_custom_kind_name,
    parse_content_ref,
    validate_content_record_id,
)

ROOT = Path(__file__).resolve().parents[1]
PLUGIN_ID = "demo-pack"


def make_entry(**overrides: Any) -> dict[str, Any]:
    entry: dict[str, Any] = {
        "kind": "content",
        "contribution_id": "relics",
        "content_kind": "relic",
        "schema_version": 1,
        "record_id_field": "relic_id",
        "keys": ["relic_id", "name", "description", "tier", "origin_ref"],
        "required_keys": ["relic_id", "name"],
        "enums": {"tier": ["minor", "major"]},
        "ref_fields": ["origin_ref"],
        "directory": "content/relics",
    }
    entry.update(overrides)
    return entry


def make_pack(
    tmp_path: Path,
    entries: list[dict[str, Any]] | None = None,
    records: dict[str, dict[str, Any]] | None = None,
    *,
    plugin_id: str = PLUGIN_ID,
) -> Path:
    pack = tmp_path / plugin_id
    pack.mkdir(parents=True, exist_ok=True)
    manifest = {"id": plugin_id, "plugin_type": "content-pack"}
    if entries is not None:
        manifest["declared_contributions"] = entries
    (pack / "plugin.json").write_text(json.dumps(manifest), encoding="utf-8")
    for relative, record in (records or {}).items():
        target = pack / relative
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_text(json.dumps(record), encoding="utf-8")
    return pack


def blockers_of(entry: dict[str, Any], **kwargs: Any) -> tuple[str, ...]:
    _, blockers = validate_content_contribution(entry, plugin_id=PLUGIN_ID, **kwargs)
    return blockers


# --------------------------------------------------------------------- refs


def test_record_id_helper_uses_the_shared_canonical_syntax() -> None:
    assert validate_content_record_id("sun_relic") == "sun_relic"
    assert validate_content_record_id("A1.b:c-d_e") == "A1.b:c-d_e"
    for bad in ("", "_leading", "has space", "x" * 121, None, 7):
        with pytest.raises(ContentRefError):
            validate_content_record_id(bad)


def test_custom_kind_name_syntax_and_reserved_names() -> None:
    assert is_custom_kind_name("relic")
    assert is_custom_kind_name("a" * 48)
    assert not is_custom_kind_name("x")
    assert not is_custom_kind_name("Relic")
    assert not is_custom_kind_name("a" * 49)
    assert not is_custom_kind_name("a-b")
    assert not is_custom_kind_name(7)
    assert RESERVED_CUSTOM_KIND_NAMES == frozenset({"base", "overrides"})
    # The syntax predicate is purely lexical; built-in names are excluded by
    # the reserved check in ``validate_content_contribution``.
    assert "relic" not in CONTENT_KINDS


def test_extra_kinds_allows_pack_kind_only_for_that_call() -> None:
    plain = parse_content_ref(
        "relic:sun_relic", default_source=f"module:{PLUGIN_ID}", extra_kinds=("relic",),
    )
    assert (plain.kind, plain.id, plain.source) == ("relic", "sun_relic", f"module:{PLUGIN_ID}")
    structured = parse_content_ref(
        {"kind": "relic", "id": "sun_relic", "source": f"module:{PLUGIN_ID}"},
        default_source="", extra_kinds=("relic",),
    )
    assert structured.kind == "relic" and structured.explicit
    assert "relic" not in CONTENT_KINDS
    assert not CONTENT_KIND_REGISTRY.supports("relic")
    with pytest.raises(ContentRefError):
        parse_content_ref("relic:sun_relic", default_source=f"module:{PLUGIN_ID}")


@pytest.mark.parametrize("extra", [
    ("relic", "relic"),
    ("monster",),
    ("base",),
    ("overrides",),
    ("Bad",),
    ("x",),
    ("a-b",),
])
def test_invalid_extra_kinds_are_rejected(extra: tuple[str, ...]) -> None:
    with pytest.raises(ContentRefError):
        parse_content_ref("item:crown", default_source="module:p", extra_kinds=extra)


def test_extra_kinds_does_not_leak_after_the_call() -> None:
    parse_content_ref("relic:sun", default_source="module:p", extra_kinds=("relic",))
    with pytest.raises(ContentRefError):
        parse_content_ref("relic:sun", default_source="module:p")


# ------------------------------------------------------------- declarations


def test_valid_declaration_returns_parsed_shape() -> None:
    declaration, blockers = validate_content_contribution(make_entry(), plugin_id=PLUGIN_ID)
    assert blockers == ()
    assert declaration is not None
    assert declaration.content_kind == "relic"
    assert declaration.contribution_id == "relics"
    assert declaration.record_id_field == "relic_id"
    assert declaration.keys == ("relic_id", "name", "description", "tier", "origin_ref")
    assert declaration.required_keys == ("relic_id", "name")
    assert declaration.enums == (("tier", ("minor", "major")),)
    assert declaration.ref_fields == ("origin_ref",)
    assert declaration.schema_version == 1
    assert declaration.directory == "content/relics"
    assert pack_owner_runtime(PLUGIN_ID) == "pack:demo-pack"


def test_optional_fields_default_and_fields_are_closed() -> None:
    entry = make_entry()
    for key in ("schema_version", "enums", "ref_fields"):
        entry.pop(key)
    declaration, blockers = validate_content_contribution(entry, plugin_id=PLUGIN_ID)
    assert blockers == () and declaration is not None
    assert declaration.schema_version == 1
    assert declaration.enums == ()
    assert declaration.ref_fields == ()
    assert blockers_of(make_entry(surprise=1)) == ("contribution_field_unknown:content.surprise",)
    assert blockers_of(make_entry(kind="mechanics")) == ("contribution_kind_incompatible:mechanics",)
    assert CONTRIBUTION_FIELDS >= {"content_kind", "record_id_field", "keys", "required_keys", "directory"}


@pytest.mark.parametrize("content_kind, expected", [
    ("", "content_kind_invalid:missing"),
    ("x", "content_kind_invalid:x"),
    ("Relic", "content_kind_invalid:Relic"),
    ("a" * 49, f"content_kind_invalid:{'a' * 49}"),
    ("relic-2", "content_kind_invalid:relic-2"),
    ("monster", "content_kind_reserved:monster"),
    ("npc", "content_kind_reserved:npc"),
    ("base", "content_kind_reserved:base"),
    ("overrides", "content_kind_reserved:overrides"),
])
def test_content_kind_must_be_a_fresh_pack_scoped_name(content_kind: str, expected: str) -> None:
    blockers = blockers_of(make_entry(content_kind=content_kind))
    assert expected in blockers


@pytest.mark.parametrize("version", [2, 0, -1, "1", True, None, 1.0])
def test_schema_version_must_be_integer_one(version: Any) -> None:
    blockers = blockers_of(make_entry(schema_version=version))
    assert any(
        token.startswith("content_kind_schema_version_unsupported:") for token in blockers
    )


@pytest.mark.parametrize("contribution_id, expected", [
    ("", "contribution_id_invalid:missing"),
    ("A", "contribution_id_invalid:A"),
    ("-x", "contribution_id_invalid:-x"),
    ("legacy-relics", "contribution_id_reserved:legacy-relics"),
])
def test_contribution_id_follows_l1_rules(contribution_id: str, expected: str) -> None:
    assert expected in blockers_of(make_entry(contribution_id=contribution_id))


@pytest.mark.parametrize("keys, field", [
    ("not-a-list", "keys"),
    ([], "keys"),
    (["relic_id", "relic_id"], "keys"),
    (["relic_id", "name", "base"], "keys"),
    (["relic_id", "name", "overrides"], "keys"),
    (["relic_id", "name", "kind"], "keys"),
    (["relic_id", "name", "Bad Name"], "keys"),
    (["relic_id", "name", *[f"k{index}" for index in range(MAX_KEYS)]], "keys"),
])
def test_keys_shape_is_fail_closed(keys: Any, field: str) -> None:
    blockers = blockers_of(make_entry(keys=keys))
    assert f"content_kind_schema_invalid:relic.{field}" in blockers


def test_required_keys_must_be_unique_subset_of_keys() -> None:
    assert blockers_of(make_entry(required_keys=["relic_id"])) == ()  # name is optional
    blockers = blockers_of(make_entry(required_keys=["relic_id", "relic_id"]))
    assert "content_kind_schema_invalid:relic.required_keys" in blockers
    blockers = blockers_of(make_entry(required_keys=["relic_id", "name", "missing"]))
    assert "content_kind_schema_invalid:relic.required_keys" in blockers
    blockers = blockers_of(make_entry(record_id_field="relic_id", required_keys=["name"]))
    assert "content_kind_schema_invalid:relic.record_id_field" in blockers


@pytest.mark.parametrize("record_id_field", ["missing", "Bad", "base", ""])
def test_record_id_field_must_be_a_declared_required_key(record_id_field: str) -> None:
    blockers = blockers_of(make_entry(record_id_field=record_id_field))
    assert "content_kind_schema_invalid:relic.record_id_field" in blockers


def test_record_id_field_not_in_keys_is_reported() -> None:
    entry = make_entry(keys=["name", "description"], required_keys=["name"], record_id_field="relic_id")
    entry.pop("enums")
    entry.pop("ref_fields")
    blockers = blockers_of(entry)
    assert "content_kind_schema_invalid:relic.record_id_field" in blockers


@pytest.mark.parametrize("enums", [
    "tier",
    {"tier": "minor"},
    {"tier": ["minor", 2]},
    {"tier": []},
    {"tier": ["minor", "minor"]},
    {"tier": ["v" * (MAX_ENUM_VALUE_CHARS + 1)]},
    {"tier": [f"v{index}" for index in range(MAX_ENUM_VALUES + 1)]},
    {"missing": ["a"]},
])
def test_enums_are_closed_string_sets(enums: Any) -> None:
    blockers = blockers_of(make_entry(enums=enums))
    assert "content_kind_schema_invalid:relic.enums" in blockers


def test_enums_optional_keys_and_null_rejected() -> None:
    entry = make_entry()
    entry.pop("enums")
    assert blockers_of(entry) == ()
    assert "content_kind_schema_invalid:relic.enums" in blockers_of(make_entry(enums=None))


@pytest.mark.parametrize("ref_fields", [
    "origin_ref",
    ["origin_ref", "origin_ref"],
    ["missing"],
    ["origin_ref", *[f"k{index}" for index in range(MAX_REF_FIELDS)]],
])
def test_ref_fields_must_be_unique_declared_keys(ref_fields: Any) -> None:
    keys = ["relic_id", "name", "origin_ref", "k0", "k1", "k2", "k3", "k4", "k5", "k6", "k7"]
    blockers = blockers_of(make_entry(ref_fields=ref_fields, keys=keys, required_keys=["relic_id", "name"], enums={"tier": ["a"]}, record_id_field="relic_id"))
    assert "content_kind_schema_invalid:relic.ref_fields" in blockers


def test_ref_fields_default_empty_and_optional() -> None:
    entry = make_entry()
    entry.pop("ref_fields")
    assert blockers_of(entry) == ()


# ---------------------------------------------------------------- directory


@pytest.mark.parametrize("raw", [
    "", ".", "/content/relics", "content/../relics", "content/./relics",
    "C:content/relics", "content/relics?x", "content/relic:s", "content/relics ",
    " content/relics", "content/a\tb", "content/a*b",
])
def test_directory_shape_rejects_unsafe_paths(raw: str) -> None:
    assert normalize_relative_content_directory(raw) is None
    assert any(
        token.startswith("content_kind_directory_invalid")
        for token in blockers_of(make_entry(directory=raw))
    )


def test_directory_normalises_backslashes() -> None:
    assert normalize_relative_content_directory("content\\relics") == "content/relics"
    declaration, blockers = validate_content_contribution(
        make_entry(directory="content\\relics"), plugin_id=PLUGIN_ID,
    )
    assert blockers == () and declaration is not None and declaration.directory == "content/relics"


def test_shallow_validation_skips_disk_checks() -> None:
    declaration, blockers = validate_content_contribution(make_entry(), plugin_id=PLUGIN_ID)
    assert blockers == () and declaration is not None
    assert any(
        token.startswith("content_kind_directory_invalid:")
        for token in blockers_of(make_entry(directory="content/../x"))
    )


def test_directory_must_exist_as_a_directory_inside_the_pack(tmp_path: Path) -> None:
    pack = make_pack(tmp_path, [make_entry()])
    _, blockers = validate_content_contribution(make_entry(), plugin_id=PLUGIN_ID, directory=pack)
    assert blockers == ("content_kind_directory_missing:content/relics",)

    (pack / "content").mkdir(parents=True)
    (pack / "content" / "relics").write_text("not a dir", encoding="utf-8")
    _, blockers = validate_content_contribution(make_entry(), plugin_id=PLUGIN_ID, directory=pack)
    assert blockers == ("content_kind_directory_missing:content/relics",)

    (pack / "content" / "relics").unlink()
    (pack / "content" / "relics").mkdir(parents=True)
    declaration, blockers = validate_content_contribution(
        make_entry(), plugin_id=PLUGIN_ID, directory=pack,
    )
    assert blockers == () and declaration is not None


def test_directory_symlink_is_rejected(tmp_path: Path) -> None:
    pack = make_pack(tmp_path, [make_entry()])
    outside = tmp_path / "outside"
    outside.mkdir()
    (pack / "content").mkdir(parents=True)
    try:
        (pack / "content" / "relics").symlink_to(outside, target_is_directory=True)
    except OSError:
        pytest.skip("symlinks are not available on this platform")
    _, blockers = validate_content_contribution(make_entry(), plugin_id=PLUGIN_ID, directory=pack)
    assert blockers == ("content_kind_directory_invalid:content/relics",)


def test_duplicate_content_kind_and_directory_are_reported() -> None:
    second = make_entry(contribution_id="relics-2")
    result = parse_content_contributions(
        {"id": PLUGIN_ID, "declared_contributions": [make_entry(), second]},
    )
    assert "content_kind_duplicate:relic" in result.blockers
    third = make_entry(contribution_id="other", content_kind="relic_other")
    result = parse_content_contributions(
        {"id": PLUGIN_ID, "declared_contributions": [make_entry(), third]},
    )
    assert "content_kind_directory_duplicate:content/relics" in result.blockers
    assert len(result.declarations) == 1


def test_duplicate_tracking_survives_an_invalid_first_entry() -> None:
    broken = make_entry(keys=["bad key"], record_id_field="relic_id")
    result = parse_content_contributions({
        "id": PLUGIN_ID,
        "declared_contributions": [broken, make_entry(contribution_id="relics-2")],
    })
    assert "content_kind_duplicate:relic" in result.blockers
    assert result.declarations == ()


# --------------------------------------------------------------- records


def test_parse_loads_records_and_preserves_nested_values(tmp_path: Path) -> None:
    entry = make_entry(
        keys=["relic_id", "name", "tier", "origin_ref", "meta"],
        enums={"tier": ["minor", "major"]},
    )
    pack = make_pack(tmp_path, [entry], {})
    target = pack / "content" / "relics"
    target.mkdir(parents=True)
    (target / "sun.json").write_text(json.dumps({
        "relic_id": "sun_relic", "name": "Sun Relic", "tier": "major",
        "origin_ref": "item:crown", "meta": {"kept": [1, 2, {"still": True}]},
    }), encoding="utf-8")
    manifest = json.loads((pack / "plugin.json").read_text(encoding="utf-8"))
    result = parse_content_contributions(manifest, directory=pack)
    assert result.blockers == ()
    record = result.records["relic"]["sun_relic"]
    assert record["meta"] == {"kept": [1, 2, {"still": True}]}
    assert set(record) == {"relic_id", "name", "tier", "origin_ref", "meta"}


def test_record_unknown_field_including_reserved_keys_is_rejected(tmp_path: Path) -> None:
    pack = make_pack(tmp_path, [make_entry()], {})
    target = pack / "content" / "relics"
    target.mkdir(parents=True)
    for name, extra in (("a.json", {"surprise": 1}), ("b.json", {"base": "x"}), ("c.json", {"kind": "x"})):
        (target / name).write_text(json.dumps({
            "relic_id": name[0], "name": "X", **extra,
        }), encoding="utf-8")
    manifest = json.loads((pack / "plugin.json").read_text(encoding="utf-8"))
    result = parse_content_contributions(manifest, directory=pack)
    assert "content_record_unknown_field:relic.surprise" in result.blockers
    assert "content_record_unknown_field:relic.base" in result.blockers
    assert "content_record_unknown_field:relic.kind" in result.blockers
    assert result.records == {}


def test_record_missing_required_field_and_enum_and_id(tmp_path: Path) -> None:
    pack = make_pack(tmp_path, [make_entry()], {})
    target = pack / "content" / "relics"
    target.mkdir(parents=True)
    (target / "missing.json").write_text(json.dumps({"relic_id": "r1"}), encoding="utf-8")
    (target / "enum.json").write_text(json.dumps({
        "relic_id": "r2", "name": "X", "tier": "legendary",
    }), encoding="utf-8")
    (target / "enumtype.json").write_text(json.dumps({
        "relic_id": "r3", "name": "X", "tier": 2,
    }), encoding="utf-8")
    (target / "noid.json").write_text(json.dumps({"name": "X"}), encoding="utf-8")
    (target / "badid.json").write_text(json.dumps({"relic_id": "bad id", "name": "X"}), encoding="utf-8")
    manifest = json.loads((pack / "plugin.json").read_text(encoding="utf-8"))
    result = parse_content_contributions(manifest, directory=pack)
    assert "content_record_missing_field:relic.name" in result.blockers
    assert result.blockers.count("content_record_enum_invalid:relic.tier") == 2
    assert "content_record_enum_invalid:relic.tier" in result.blockers
    assert "content_record_id_invalid:relic:noid.json" in result.blockers
    assert "content_record_id_invalid:relic:badid.json" in result.blockers
    assert result.records == {}


def test_record_duplicate_id_is_a_blocker_not_an_overwrite(tmp_path: Path) -> None:
    pack = make_pack(tmp_path, [make_entry()], {})
    target = pack / "content" / "relics"
    target.mkdir(parents=True)
    (target / "a.json").write_text(json.dumps({"relic_id": "same", "name": "A"}), encoding="utf-8")
    (target / "b.json").write_text(json.dumps({"relic_id": "same", "name": "B"}), encoding="utf-8")
    manifest = json.loads((pack / "plugin.json").read_text(encoding="utf-8"))
    result = parse_content_contributions(manifest, directory=pack)
    assert result.blockers == ("content_record_duplicate_id:relic.same",)
    assert result.records == {}


def test_record_files_are_loaded_recursively_and_sorted(tmp_path: Path) -> None:
    entry = make_entry(
        keys=["relic_id", "name", "tier", "origin_ref"],
        enums={"tier": ["minor", "major"]},
    )
    pack = make_pack(tmp_path, [entry], {})
    target = pack / "content" / "relics"
    (target / "sub").mkdir(parents=True)
    (target / "b.json").write_text(json.dumps({"relic_id": "b", "name": "B"}), encoding="utf-8")
    (target / "sub" / "a.json").write_text(json.dumps({"relic_id": "a", "name": "A"}), encoding="utf-8")
    manifest = json.loads((pack / "plugin.json").read_text(encoding="utf-8"))
    result = parse_content_contributions(manifest, directory=pack)
    assert result.blockers == ()
    assert sorted(result.records["relic"]) == ["a", "b"]


@pytest.mark.parametrize("payload, expected", [
    (b"[1, 2]", "content_record_not_object:relic:bad.json"),
    (b"not json", "content_record_invalid_json:relic:bad.json"),
    (b"\xff\xfe", "content_record_invalid_json:relic:bad.json"),
])
def test_non_object_and_unparseable_record_files(tmp_path: Path, payload: bytes, expected: str) -> None:
    pack = make_pack(tmp_path, [make_entry()], {})
    target = pack / "content" / "relics"
    target.mkdir(parents=True)
    (target / "bad.json").write_bytes(payload)
    manifest = json.loads((pack / "plugin.json").read_text(encoding="utf-8"))
    result = parse_content_contributions(manifest, directory=pack)
    assert result.blockers == (expected,)
    assert result.records == {}


def test_record_too_large_and_limit_exceeded(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    pack = make_pack(tmp_path, [make_entry()], {})
    target = pack / "content" / "relics"
    target.mkdir(parents=True)
    big = json.dumps({"relic_id": "big", "name": "B", "padding": "x" * MAX_RECORD_BYTES})
    (target / "big.json").write_text(big, encoding="utf-8")
    manifest = json.loads((pack / "plugin.json").read_text(encoding="utf-8"))
    result = parse_content_contributions(manifest, directory=pack)
    assert "content_record_too_large:relic:big.json" in result.blockers

    (target / "big.json").unlink()
    monkeypatch.setattr(custom_kinds, "MAX_RECORDS_PER_KIND", 2)
    for index in range(3):
        (target / f"r{index}.json").write_text(
            json.dumps({"relic_id": f"r{index}", "name": "R"}), encoding="utf-8",
        )
    result = parse_content_contributions(manifest, directory=pack)
    assert result.blockers == ("content_record_limit_exceeded:relic",)
    assert result.records == {}
    assert MAX_RECORDS_PER_KIND == 1000


def test_record_refs_builtin_and_pack_kinds_and_reject_unknown(tmp_path: Path) -> None:
    relic_entry = make_entry(contribution_id="relics")
    charm_entry = make_entry(
        contribution_id="charms", content_kind="charm",
        record_id_field="charm_id", keys=["charm_id", "name", "relic_ref", "spell_ref"],
        required_keys=["charm_id", "name"], enums={}, ref_fields=["relic_ref", "spell_ref"],
        directory="content/charms",
    )
    pack = make_pack(tmp_path, [relic_entry, charm_entry], {})
    (pack / "content" / "relics").mkdir(parents=True)
    (pack / "content" / "charms").mkdir(parents=True)
    (pack / "content" / "relics" / "sun.json").write_text(json.dumps({
        "relic_id": "sun_relic", "name": "Sun", "origin_ref": "spell:light",
    }), encoding="utf-8")
    (pack / "content" / "charms" / "good.json").write_text(json.dumps({
        "charm_id": "charm_one", "name": "Charm",
        "relic_ref": {"kind": "relic", "id": "sun_relic", "source": f"module:{PLUGIN_ID}"},
        "spell_ref": "spell:light",
    }), encoding="utf-8")
    manifest = json.loads((pack / "plugin.json").read_text(encoding="utf-8"))
    result = parse_content_contributions(manifest, directory=pack)
    assert result.blockers == ()
    assert set(result.records["relic"]) == {"sun_relic"}
    assert set(result.records["charm"]) == {"charm_one"}

    (pack / "content" / "charms" / "foreign.json").write_text(json.dumps({
        "charm_id": "charm_two", "name": "Charm",
        "relic_ref": "otherkind:thing", "spell_ref": "spell:light",
    }), encoding="utf-8")
    (pack / "content" / "charms" / "broken.json").write_text(json.dumps({
        "charm_id": "charm_three", "name": "Charm",
        "relic_ref": "relic:missing id", "spell_ref": 42,
    }), encoding="utf-8")
    result = parse_content_contributions(manifest, directory=pack)
    assert result.blockers.count("content_record_ref_invalid:charm.relic_ref") == 2
    assert result.blockers.count("content_record_ref_invalid:charm.spell_ref") == 1
    assert "charm" not in result.records and set(result.records["relic"]) == {"sun_relic"}


def test_undeclared_ref_field_is_plain_value(tmp_path: Path) -> None:
    entry = make_entry(ref_fields=[])
    pack = make_pack(tmp_path, [entry], {
        "content/relics/a.json": {
            "relic_id": "a1", "name": "A", "note_ref": "not a ref at all",
        },
    })
    manifest = json.loads((pack / "plugin.json").read_text(encoding="utf-8"))
    manifest["declared_contributions"][0]["keys"].append("note_ref")
    (pack / "plugin.json").write_text(json.dumps(manifest), encoding="utf-8")
    (pack / "content" / "relics").mkdir(parents=True, exist_ok=True)
    (pack / "content" / "relics" / "a.json").write_text(json.dumps({
        "relic_id": "a1", "name": "A", "note_ref": "not a ref at all",
    }), encoding="utf-8")
    result = parse_content_contributions(manifest, directory=pack)
    assert result.blockers == ()
    assert result.records["relic"]["a1"]["note_ref"] == "not a ref at all"


def test_record_file_symlink_is_rejected(tmp_path: Path) -> None:
    pack = make_pack(tmp_path, [make_entry()], {})
    target = pack / "content" / "relics"
    target.mkdir(parents=True)
    outside = tmp_path / "elsewhere.json"
    outside.write_text(json.dumps({"relic_id": "a", "name": "A"}), encoding="utf-8")
    try:
        (target / "a.json").symlink_to(outside)
    except OSError:
        pytest.skip("symlinks are not available on this platform")
    manifest = json.loads((pack / "plugin.json").read_text(encoding="utf-8"))
    result = parse_content_contributions(manifest, directory=pack)
    assert result.blockers == ("content_record_unsafe_file:relic:a.json",)


def test_parse_ignores_non_content_contributions(tmp_path: Path) -> None:
    pack = make_pack(tmp_path, [{
        "kind": "mechanics", "contribution_id": "core", "entry": "mechanics/core.wasm",
        "sha256": "sha256:" + "0" * 64, "api_version": 1, "hooks": ["resolve"],
        "capabilities": ["rng"], "state_schema_version": 1,
    }], {})
    manifest = json.loads((pack / "plugin.json").read_text(encoding="utf-8"))
    result = parse_content_contributions(manifest, directory=pack)
    assert result.declarations == () and result.records == {} and result.blockers == ()
    assert parse_content_contributions({"id": PLUGIN_ID}).declarations == ()


# -------------------------------------------------------------- record API


def test_validate_custom_record_returns_copy_and_raises_first_token() -> None:
    declaration, blockers = validate_content_contribution(make_entry(), plugin_id=PLUGIN_ID)
    assert declaration is not None and blockers == ()
    payload: dict[str, Any] = {"relic_id": "r1", "name": "N", "tier": "minor"}
    record = validate_custom_record(
        declaration, payload, extra_kinds=(), default_source=f"module:{PLUGIN_ID}",
    )
    assert record == {"relic_id": "r1", "name": "N", "tier": "minor"}
    payload["relic_id"] = "changed"
    assert record["relic_id"] == "r1"
    with pytest.raises(ContentKindError) as excinfo:
        validate_custom_record(declaration, {"relic_id": "r1"})
    assert excinfo.value.token == "content_record_missing_field:relic.name"
    with pytest.raises(ContentKindError) as excinfo:
        validate_custom_record(declaration, ["not", "object"])  # type: ignore[arg-type]
    assert excinfo.value.token == "content_record_not_object"
    with pytest.raises(ContentKindError) as excinfo:
        validate_custom_record(declaration, {
            "relic_id": "r1", "name": "N", "origin_ref": "relic:other",
        }, default_source=f"module:{PLUGIN_ID}")
    assert excinfo.value.token == "content_record_ref_invalid:relic.origin_ref"


def test_validate_custom_record_rejects_duplicate_enum_shapes() -> None:
    declaration = ContentKindDeclaration(
        content_kind="relic", contribution_id="relics", record_id_field="relic_id",
        keys=("relic_id", "name", "tier"), required_keys=("relic_id", "name"),
        enums=(("tier", ("minor",)),), directory="content/relics",
    )
    with pytest.raises(ContentKindError):
        validate_custom_record(declaration, {"relic_id": "r1", "name": "N", "tier": "major"})


# ------------------------------------------------------------ kind contracts


def test_build_pack_kind_contracts_uses_local_registry_only() -> None:
    declaration, _ = validate_content_contribution(make_entry(), plugin_id=PLUGIN_ID)
    assert declaration is not None
    registry = build_pack_kind_contracts(PLUGIN_ID, [declaration])
    assert isinstance(registry, KindContractRegistry)
    contract = registry.lookup("relic", owner_runtime=f"{PACK_KIND_OWNER_PREFIX}{PLUGIN_ID}")
    assert contract.kind == "relic"
    assert contract.owner_runtime == "pack:demo-pack"
    assert contract.support_level == "supported"
    assert contract.base_allowed is False and contract.variant is None
    assert contract.record_id_field == "relic_id"
    assert contract.keys == declaration.keys
    assert contract.required_keys == declaration.required_keys
    assert contract.enums == declaration.enums
    assert contract.validate({"relic_id": "r1", "name": "N", "origin_ref": "item:crown"}) == {
        "relic_id": "r1", "name": "N", "origin_ref": "item:crown",
    }
    with pytest.raises(ContentKindError):
        contract.validate({"relic_id": "r1"})
    assert registry.contracts() == (contract,)
    # The global registry is untouched.
    assert registered_kind_contracts(owner_runtime="pack:demo-pack") == ()
    assert neutral.DEFAULT_REGISTRY.contracts() == registered_kind_contracts()
    # A second call yields an independent registry.
    other = build_pack_kind_contracts("other-pack", [declaration])
    assert other.contracts(owner_runtime="pack:other-pack")
    assert registry.contracts(f"pack:{PLUGIN_ID}") == (contract,)


def test_kind_allowed_for_is_scoped_to_pack_owners() -> None:
    custom = dict(kind="relic", record_id_field="relic_id", keys=("relic_id", "name"),
                  required_keys=("relic_id",), validator=lambda record: record)
    contract = KindContract(owner_runtime="pack:demo-pack", **custom)
    assert contract.owner_runtime == "pack:demo-pack"
    with pytest.raises(ValueError):
        KindContract(owner_runtime="core:test-runtime", **custom)
    with pytest.raises(ValueError):
        KindContract(owner_runtime="pack:", **custom)
    for reserved in ("base", "overrides"):
        with pytest.raises(ValueError):
            KindContract(
                kind=reserved, owner_runtime="pack:demo-pack", record_id_field="relic_id",
                keys=("relic_id",), required_keys=("relic_id",), validator=lambda record: record,
            )
    with pytest.raises(ValueError):
        KindContract(
            kind="monster_2", owner_runtime="core:dnd2024", record_id_field="monster_id",
            keys=("monster_id",), required_keys=("monster_id",), validator=lambda record: record,
        )
    declared_only = KindContract(kind="relic", owner_runtime="pack:demo-pack", support_level="declared_only")
    assert declared_only.validator is None
    fresh = KindContractRegistry()
    fresh.register(declared_only)
    assert fresh.lookup("relic", owner_runtime="pack:demo-pack") == declared_only


# --------------------------------------------------------------- neutrality


def test_custom_kinds_imports_only_stdlib_and_content_modules() -> None:
    source = (ROOT / "src" / "content_modules" / "custom_kinds.py").read_text(encoding="utf-8")
    tree = ast.parse(source)
    imported: set[str] = set()
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            imported.update(alias.name for alias in node.names)
        elif isinstance(node, ast.ImportFrom) and node.module:
            imported.add(node.module)
    for module in imported:
        assert module.split(".")[0] not in {"wasmtime", "wasmer"}, module
        assert not module.startswith(("src.rulesets", "src.webui", "src.plugin_host")), module
        assert module.startswith("src.content_modules") or module.split(".")[0] in (
            sys.stdlib_module_names
        ), module


def test_refs_module_stays_the_authority_for_custom_kind_names() -> None:
    source = (ROOT / "src" / "content_modules" / "kind_contracts.py").read_text(encoding="utf-8")
    assert "is_custom_kind_name" in source
    assert "^[a-z][a-z0-9_]" not in source  # syntax lives once in refs.py
    assert "relic" not in CONTENT_KINDS
