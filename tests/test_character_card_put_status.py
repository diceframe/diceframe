"""Route-level status codes for ``PUT /api/character-cards/{card_id}``.

A rejected edit must not look like success over plain HTTP: success is 200,
business failures answer 4xx (404 missing card, 413 oversize passport
payload, 422 validation / rules-aware rejection) while keeping the existing
``ok: False`` payload and error code.
"""

from __future__ import annotations

import json

import pytest

from src.webui.player_passports import PASSPORT_HEADER, PlayerPassportStore
from src.webui.routes import character_cards as card_routes
from src.webui.services.character_cards import (
    CharacterCardDependencies,
    list_character_cards,
    save_character_card,
    update_character_card,
)


class _CardApi:
    def __init__(self, deps: CharacterCardDependencies):
        self._deps = deps

    def list_character_cards(self):
        return list_character_cards(self._deps)

    def save_character_card(self, body):
        return save_character_card(self._deps, body)

    def update_character_card(self, card_id, body, *, expected_owner_scope=None):
        return update_character_card(
            self._deps, card_id, body, expected_owner_scope=expected_owner_scope,
        )


class _Request:
    def __init__(self, app, *, owner=False, headers=None, body=None, card_id=""):
        self.app = app
        self._owner = owner
        self.headers = dict(headers or {})
        self._body = body or {}
        self.match_info = {"card_id": card_id}
        self.can_read_body = body is not None

    def get(self, key, default=None):
        if key == "owner_authenticated":
            return self._owner
        if key == "access_password_configured":
            return True
        return default

    async def json(self):
        return self._body


async def _put(app, card_id, body, *, owner=False, headers=None):
    response = await card_routes.api_character_card_update(
        _Request(app, owner=owner, headers=headers, body=body, card_id=card_id),
    )
    return response.status, json.loads(response.text)


@pytest.mark.asyncio
async def test_put_success_missing_card_and_invalid_profiles(tmp_path):
    deps = CharacterCardDependencies(cards_path=tmp_path / "cards.json")
    app = {"api": _CardApi(deps)}
    card = save_character_card(deps, {"character_name": "艾琳", "race": "人类"})["card"]

    status, body = await _put(app, card["id"], {"character_name": "艾琳·改"}, owner=True)
    assert status == 200
    assert body["ok"] is True
    assert body["card"]["character_name"] == "艾琳·改"

    status, body = await _put(app, "missing_card", {"character_name": "无"}, owner=True)
    assert status == 404
    assert body["ok"] is False
    assert body["error_code"] == "character_cards_card_missing_with_id"

    status, body = await _put(app, card["id"], {"roleplay_profile": {"bogus": 1}}, owner=True)
    assert status == 422
    assert body["error_code"] == "invalid_roleplay_profile"

    status, body = await _put(app, card["id"], {"profile": {"bogus": "x"}}, owner=True)
    assert status == 422
    assert body["error_code"] == "invalid_persona_profile"

    # Rejected writes leave the stored card untouched.
    assert json.loads((tmp_path / "cards.json").read_text(encoding="utf-8"))[0]["character_name"] == "艾琳·改"


@pytest.mark.asyncio
async def test_put_ruleset_card_rejects_legacy_edit_but_allows_share_toggle(tmp_path):
    cards_path = tmp_path / "cards.json"
    cards_path.write_text(json.dumps([{
        "id": "pro_1",
        "schema_version": 2,
        "character_name": "权威冒险者",
        "rule_id": "dnd2024_srd",
        "ruleset_character": {"schema_version": 1},
        "attributes": {},
        "skills": [],
    }], ensure_ascii=False), encoding="utf-8")
    deps = CharacterCardDependencies(
        cards_path=cards_path,
        is_ruleset_card=lambda card: bool(card.get("ruleset_character")),
    )
    app = {"api": _CardApi(deps)}

    status, body = await _put(app, "pro_1", {"character_name": "篡改名"}, owner=True)
    assert status == 422
    assert body["ok"] is False
    assert body["error_code"] == "RULESET_CHARACTER_OPERATION_REQUIRED"

    status, body = await _put(app, "pro_1", {"owner_scope": "shared"}, owner=True)
    assert status == 200
    assert body["ok"] is True
    assert body["card"]["owner_scope"] == "shared"


@pytest.mark.asyncio
async def test_put_passport_oversize_card_payload_returns_413(tmp_path):
    store = PlayerPassportStore(tmp_path / "player_passports.json")
    passport = store.issue("Player A")
    cards_path = tmp_path / "cards.json"
    cards_path.write_text(json.dumps([{
        "id": "pass_1",
        "schema_version": 2,
        "character_name": "玩家A的卡",
        "owner_scope": passport["scope"],
        "attributes": {},
        "skills": [],
    }], ensure_ascii=False), encoding="utf-8")
    deps = CharacterCardDependencies(cards_path=cards_path)
    app = {"api": _CardApi(deps), "player_passport_store": store}

    status, body = await _put(
        app,
        "pass_1",
        {"character_name": "玩家A的卡", "background": "x" * (300 * 1024)},
        headers={PASSPORT_HEADER: passport["token"]},
    )
    assert status == 413
    assert body["ok"] is False
    assert body["error_code"] == "card_payload_too_large"
