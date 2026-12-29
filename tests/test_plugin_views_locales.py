"""Declarative views locale table tests (L4a)."""

from __future__ import annotations

import json
from pathlib import Path

from src.plugin_host.views import (
    load_view_locales,
    resolve_view_string,
    validate_view_locale_payload,
)
from src.plugin_host.views.locales import language_candidates


def payload(**overrides) -> dict:
    data = {
        "locale_schema_version": 1,
        "locale": "en",
        "strings": {"view.demo.title": "Demo"},
    }
    data.update(overrides)
    return data


def test_valid_payload_passes() -> None:
    assert validate_view_locale_payload(payload(), label="en.json") == ()


def test_payload_rejects_unknown_fields_and_bad_shapes() -> None:
    assert validate_view_locale_payload(payload(extra=1), label="en.json") == (
        "views_locale_invalid:en.json:field:extra",
    )
    assert validate_view_locale_payload(payload(locale_schema_version=2), label="en.json") == (
        "views_locale_invalid:en.json:schema_version",
    )
    assert validate_view_locale_payload(payload(locale=""), label="en.json") == (
        "views_locale_invalid:en.json:locale",
    )
    assert validate_view_locale_payload(payload(strings=[]), label="en.json") == (
        "views_locale_invalid:en.json:strings",
    )
    assert validate_view_locale_payload("nope", label="en.json") == (
        "views_locale_invalid:en.json:not_object",
    )


def test_payload_rejects_bad_keys_values_and_forbidden_text() -> None:
    assert validate_view_locale_payload(
        payload(strings={"Bad Key": "x"}), label="en.json",
    ) == ("views_locale_invalid:en.json:key:Bad Key",)
    assert validate_view_locale_payload(
        payload(strings={"view.demo.title": 5}), label="en.json",
    ) == ("views_locale_invalid:en.json:value:view.demo.title",)
    assert validate_view_locale_payload(
        payload(strings={"view.demo.title": "a" * 301}), label="en.json",
    ) == ("views_locale_invalid:en.json:too_long:view.demo.title",)
    for forbidden in ("<b>x</b>", "{{ x }}", "javascript:alert(1)", "a|b"):
        blockers = validate_view_locale_payload(
            payload(strings={"view.demo.title": forbidden}), label="en.json",
        )
        assert blockers == ("views_locale_invalid:en.json:forbidden:view.demo.title",)
    too_many = {f"view.demo.k{index}": "x" for index in range(501)}
    assert validate_view_locale_payload(payload(strings=too_many), label="en.json") == (
        "views_locale_invalid:en.json:limit",
    )


def test_load_view_locales_reads_valid_files_and_rejects_bad_ones(tmp_path: Path) -> None:
    assert load_view_locales(tmp_path) == ({}, ())
    root = tmp_path / "locales" / "views"
    root.mkdir(parents=True)
    (root / "en.json").write_text(json.dumps(payload()), encoding="utf-8")
    (root / "zh-CN.json").write_text(json.dumps({
        "locale_schema_version": 1,
        "locale": "zh-CN",
        "strings": {"view.demo.title": "演示"},
    }), encoding="utf-8")
    locales, blockers = load_view_locales(tmp_path)
    assert blockers == ()
    assert locales["en"]["view.demo.title"] == "Demo"
    assert locales["zh-CN"]["view.demo.title"] == "演示"

    (root / "de.json").write_text(json.dumps(payload(locale="fr")), encoding="utf-8")
    (root / "notes.txt").write_text("x", encoding="utf-8")
    locales, blockers = load_view_locales(tmp_path)
    assert "views_locale_invalid:de.json:name_mismatch" in blockers
    assert "views_locale_invalid:notes.txt" in blockers
    assert "de" not in locales


def test_resolve_fallback_chain() -> None:
    locales = {
        "en": {"view.demo.title": "Demo", "view.demo.only_en": "Only EN"},
        "zh-CN": {"view.demo.title": "演示"},
    }
    assert language_candidates("zh-CN", "zh-CN")[0] == "zh-CN"
    assert resolve_view_string(locales, "zh-CN", "zh-CN", "view.demo.title") == ("演示", True)
    assert resolve_view_string(locales, "ja", "zh-CN", "view.demo.title") == ("Demo", True)
    assert resolve_view_string(locales, "ja", "zh-CN", "view.demo.only_en") == ("Only EN", True)
    assert resolve_view_string(locales, "fr", "en", "view.demo.missing") == ("view.demo.missing", False)
    assert resolve_view_string({}, "en", "en", "view.demo.title") == ("view.demo.title", False)

def test_locale_dir_symlink_escape_fails_closed(tmp_path: Path) -> None:
    outside = tmp_path / "outside"
    views = outside / "views"
    views.mkdir(parents=True)
    (views / "en.json").write_text(json.dumps(payload()), encoding="utf-8")
    pack = tmp_path / "pack"
    pack.mkdir()
    try:
        (pack / "locales").symlink_to(outside, target_is_directory=True)
    except (OSError, NotImplementedError):
        import pytest

        pytest.skip("symlinks are not available on this platform")
    locales, blockers = load_view_locales(pack)
    assert locales == {}
    assert "views_locale_invalid:locales/views" in blockers


def test_locale_file_symlink_is_rejected(tmp_path: Path) -> None:
    outside = tmp_path / "secret.json"
    outside.write_text(json.dumps(payload()), encoding="utf-8")
    root = tmp_path / "pack" / "locales" / "views"
    root.mkdir(parents=True)
    try:
        (root / "en.json").symlink_to(outside)
    except (OSError, NotImplementedError):
        import pytest

        pytest.skip("symlinks are not available on this platform")
    locales, blockers = load_view_locales(tmp_path / "pack")
    assert locales == {}
    assert "views_locale_invalid:en.json" in blockers
