"""Regression tests for Wave 1 import/export round-trip fixes."""

from __future__ import annotations

import base64
import hashlib
import io
import json
import zipfile
from pathlib import Path
from types import SimpleNamespace

import pytest
from PIL import Image

from src.engine.game_registry import GameRegistry
from src.engine.persistence import import_save_zip
from src.webui.services import avatars, character_cards, game_packages


def _make_png_bytes(color: tuple[int, int, int] = (64, 128, 220)) -> bytes:
    buf = io.BytesIO()
    Image.new("RGB", (64, 64), color).save(buf, format="PNG")
    return buf.getvalue()


@pytest.mark.asyncio
async def test_settled_save_zip_with_finale_and_portraits_reimports_cleanly(tmp_path: Path):
    src_avatars = tmp_path / "src_avatars"
    dst_avatars = tmp_path / "dst_avatars"
    uploaded = avatars.save_avatar_upload(src_avatars, base64.b64encode(_make_png_bytes()).decode("ascii"), "hero.png")
    assert uploaded["ok"] is True
    old_asset_id = uploaded["portrait"]["asset_id"]

    save_dir = tmp_path / "saves" / "web_orig_bot"
    save_dir.mkdir(parents=True)
    state_path = save_dir / "state.json"
    char_hash = hashlib.sha256(b"u1").hexdigest()
    state_payload = {
        "schema_version": 2,
        "game_key": ["web", "orig", "bot"],
        "state": "ended",
        "gm_uid": "gm",
        "world_name": "Ashen Keep",
        "rule_id": "dnd5e",
        "players": {
            "u1": {
                "user_id": "u1",
                "character_name": "Lyra",
                "portrait": {"kind": "upload", "asset_id": old_asset_id},
                "character_sheet": {
                    "character_name": "Lyra",
                    "portrait": {"kind": "upload", "asset_id": old_asset_id},
                },
            },
        },
        "modules": {
            "run_finale": {
                "schema_version": 1,
                "job": None,
                "deliveries": {},
                "archive": {
                    "id": "fin-1",
                    "run_id": "run-1",
                    "status": "ended",
                    "epilogue": "Peace returns.",
                    "recap": "The party prevailed.",
                    "gm_notes": "Secret note.",
                    "source": [],
                    "receipt": {"settled": True},
                    "characters": {"u1": {"character_name": "Lyra", "hp": 12, "max_hp": 12}},
                },
            },
        },
    }
    state_path.write_text(json.dumps(state_payload, ensure_ascii=False), encoding="utf-8")

    registry = GameRegistry(tmp_path / "dst_saves")
    fake_instance = SimpleNamespace(gm_uid="gm", world_name="Ashen Keep")
    svc = game_packages.GamePackageService(
        game_packages.GamePackageDependencies(
            parse_game_key=lambda raw: tuple(raw.split("|")),  # type: ignore[return-value]
            get_instance=lambda _k: fake_instance,
            state_path_for=lambda _k: state_path,
            import_save_zip=registry.import_save_zip,
            resolve_scene_image_file=lambda _ref: None,
            resolve_map_background_file=lambda _ref: None,
            save_scene_image_upload=lambda _b64: {"ok": False},
            save_map_background_upload=lambda _b64: {"ok": False},
            resolve_avatar_file=lambda aid: avatars.avatar_file(src_avatars, aid),
            save_avatar_upload=lambda b64, name="": avatars.save_avatar_upload(dst_avatars, b64, name),
        )
    )

    exported = svc.export_game_package("web|orig|bot")
    assert exported["ok"] is True
    with zipfile.ZipFile(io.BytesIO(exported["payload"])) as zf:
        names = set(zf.namelist())
        assert "finale/epilogue.md" in names
        assert f"finale/characters/{char_hash}.json" in names
        assert f"portraits/{old_asset_id}.webp" in names

    imported = await svc.import_game_package(exported["payload"])
    assert imported["ok"] is True
    assert avatars.avatar_file(dst_avatars, old_asset_id) is not None


@pytest.mark.asyncio
async def test_save_zip_still_rejects_traversal_in_finale_or_portraits(tmp_path: Path):
    registry = GameRegistry(tmp_path / "saves")
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w") as zf:
        zf.writestr("state.json", json.dumps({"game_key": ["web", "x", "bot"]}))
        zf.writestr("finale/../evil.txt", "boom")
    res = await import_save_zip(registry, buf.getvalue())
    assert res["ok"] is False


@pytest.mark.asyncio
async def test_character_cards_batch_zip_and_portable_portrait_roundtrip(tmp_path: Path):
    src_avatars = tmp_path / "src_avatars"
    dst_avatars = tmp_path / "dst_avatars"
    uploaded = avatars.save_avatar_upload(src_avatars, base64.b64encode(_make_png_bytes((200, 90, 40))).decode("ascii"), "c1.png")
    assert uploaded["ok"] is True
    asset_id = uploaded["portrait"]["asset_id"]

    src_deps = character_cards.CharacterCardDependencies(
        cards_path=tmp_path / "src_cards.json",
        resolve_avatar_file=lambda aid: avatars.avatar_file(src_avatars, aid),
        save_avatar_upload=lambda b64, name="": avatars.save_avatar_upload(src_avatars, b64, name),
    )
    dst_deps = character_cards.CharacterCardDependencies(
        cards_path=tmp_path / "dst_cards.json",
        resolve_avatar_file=lambda aid: avatars.avatar_file(dst_avatars, aid),
        save_avatar_upload=lambda b64, name="": avatars.save_avatar_upload(dst_avatars, b64, name),
    )

    c1 = character_cards.save_character_card(src_deps, {
        "id": "card_alpha",
        "character_name": "Alpha",
        "rule_id": "dnd5e",
        "attributes": {"str": 16},
        "portrait": {"kind": "upload", "asset_id": asset_id},
        "ruleset_character": {"schema": "dnd2024", "class_ref": "srd:fighter"},
    })["card"]
    c2 = character_cards.save_character_card(src_deps, {
        "id": "card_beta",
        "character_name": "Beta",
        "rule_id": "dnd5e",
        "attributes": {"int": 17},
    })["card"]

    exported = character_cards.export_character_cards(src_deps, [c1["id"], c2["id"]])
    assert exported["ok"] is True
    assert exported["content_type"] == "application/zip"

    res = await character_cards.import_character_card(
        dst_deps,
        file_data=base64.b64encode(exported["payload"]).decode("ascii"),
        file_name=exported["filename"],
    )
    assert res["ok"] is True
    assert res["format"] == "diceframe_zip"
    assert res["imported"] == 2
    assert avatars.avatar_file(dst_avatars, asset_id) is not None

    stored = {row["character_name"]: row for row in character_cards.read_library(dst_deps)}
    assert "Alpha" in stored and "Beta" in stored
    assert stored["Alpha"]["ruleset_character"] == {"schema": "dnd2024", "class_ref": "srd:fighter"}
    assert "portrait_bundle" not in stored["Alpha"]
