# -*- coding: utf-8 -*-
"""Tests for offline Ed25519 honors verification, local persistence, and HTTP routes."""

from __future__ import annotations

import ast
import base64
import json
from pathlib import Path
from types import SimpleNamespace

import pytest
from aiohttp import web
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey
from cryptography.hazmat.primitives.serialization import Encoding, PublicFormat

from src.localization.messages import (
    REQUIRED_LOCALES,
    catalog_keys,
    reset_request_language,
    set_request_language,
)
from src.webui.routes import honors as honors_routes
from src.webui.routes.auth import ACCESS_PASSWORD_CONFIGURED_KEY
from src.webui.routes.honors import HONORS_SERVICE_KEY, register_honors
from src.webui.services import honors as honors_service
from src.webui.services.honors import (
    HonorsService,
    HonorsTokenError,
    builtin_badge_catalog,
    load_ed25519_public_key,
    sign_honors_token,
    verify_honors_token,
)


class _FakeRequest:
    """Handler-level request stub: mapping-style ``.get`` over any key type."""

    def __init__(
        self,
        app,
        *,
        body=None,
        body_error=None,
        query=None,
        headers=None,
        state=None,
    ) -> None:
        self.app = app
        self.query = query or {}
        self.headers = headers or {}

        async def _json():
            if body_error is not None:
                raise ValueError(body_error)
            return body if body is not None else {}

        self.json = _json
        self._state = dict(state or {})

    def get(self, key, default=None):
        return self._state.get(key, default)


def _generate_keypair() -> tuple[Ed25519PrivateKey, str]:
    private_key = Ed25519PrivateKey.generate()
    pub_raw = private_key.public_key().public_bytes(Encoding.Raw, PublicFormat.Raw)
    pub_b64 = base64.urlsafe_b64encode(pub_raw).rstrip(b"=").decode("ascii")
    return private_key, pub_b64


def test_sign_and_verify_honors_token_roundtrip():
    private_key, pub_b64 = _generate_keypair()
    public_key = load_ed25519_public_key(pub_b64)
    token = sign_honors_token(
        {
            "id": "DF-0042",
            "name": "星界旅人",
            "badges": ["pioneer", "world_weaver", "pioneer"],
            "iat": 1764300000,
        },
        private_key,
    )
    payload = verify_honors_token(token, public_key)
    assert payload == {
        "id": "DF-0042",
        "name": "星界旅人",
        "badges": ["pioneer", "world_weaver"],
        "iat": 1764300000,
    }


def test_verify_honors_token_rejects_tampering_and_bad_format():
    private_key, pub_b64 = _generate_keypair()
    other_key, _ = _generate_keypair()
    public_key = load_ed25519_public_key(pub_b64)

    valid = sign_honors_token(
        {"id": "DF-0001", "name": "Tester", "badges": ["pioneer"], "iat": 1764300000},
        private_key,
    )
    prefix, payload_seg, sig_seg = valid.split(".")

    # Tampered payload
    tampered_payload = base64.urlsafe_b64encode(
        json.dumps(
            {"id": "DF-0001", "name": "Hacked", "badges": ["pioneer"], "iat": 1764300000}
        ).encode("utf-8")
    ).rstrip(b"=").decode("ascii")
    with pytest.raises(HonorsTokenError) as exc_info:
        verify_honors_token(f"{prefix}.{tampered_payload}.{sig_seg}", public_key)
    assert exc_info.value.code == "invalid_signature"

    # Wrong signing key
    wrong_key_token = sign_honors_token(
        {"id": "DF-0001", "name": "Tester", "badges": ["pioneer"], "iat": 1764300000},
        other_key,
    )
    with pytest.raises(HonorsTokenError) as exc_info:
        verify_honors_token(wrong_key_token, public_key)
    assert exc_info.value.code == "invalid_signature"

    # Bad prefix
    with pytest.raises(HonorsTokenError) as exc_info:
        verify_honors_token(f"BAD1.{payload_seg}.{sig_seg}", public_key)
    assert exc_info.value.code == "invalid_format"


@pytest.mark.asyncio
async def test_honors_service_persistence_featured_and_tamper_fail_closed(tmp_path: Path):
    private_key, pub_b64 = _generate_keypair()
    service = HonorsService(tmp_path, public_key_b64=pub_b64, api_base="")

    assert service.get_state()["active"] is None

    token = sign_honors_token(
        {
            "id": "DF-0042",
            "name": "星界旅人",
            "badges": ["pioneer", "world_weaver", "voyage_mark"],
            "iat": 1764300000,
        },
        private_key,
    )
    activated = service.activate_token(token)
    assert activated["active"]["id"] == "DF-0042"
    assert activated["active"]["featured_badge_id"] == "pioneer"

    updated = service.set_featured_badge("world_weaver")
    assert updated["active"]["featured_badge_id"] == "world_weaver"

    with pytest.raises(HonorsTokenError) as exc_info:
        service.set_featured_badge("arcane_forger")
    assert exc_info.value.code == "badge_not_owned"

    # Offline wall separates listed items and counter badges
    wall = await service.fetch_wall()
    assert wall["source"] == "offline"
    assert len(wall["items"]) == 1
    assert wall["items"][0]["badges"] == ["pioneer", "world_weaver"]
    assert wall["counters"] == {"voyage_mark": 1}

    # Re-reading from a fresh service preserves verified state
    reloaded = HonorsService(tmp_path, public_key_b64=pub_b64, api_base="")
    assert reloaded.get_state()["active"]["featured_badge_id"] == "world_weaver"

    # Tampering with stored file fails closed
    store_file = tmp_path / "honors.json"
    raw = json.loads(store_file.read_text(encoding="utf-8"))
    raw["token"] = token[:-4] + "AAAA"
    store_file.write_text(json.dumps(raw), encoding="utf-8")
    tampered_state = reloaded.get_state()
    assert tampered_state["active"] is None
    assert tampered_state["warning"] == "invalid_signature"

    cleared = reloaded.clear_credential()
    assert cleared["active"] is None
    assert not store_file.exists()


@pytest.mark.asyncio
async def test_honors_http_routes_end_to_end(tmp_path: Path):
    private_key, pub_b64 = _generate_keypair()
    app = web.Application()
    app[HONORS_SERVICE_KEY] = HonorsService(tmp_path, public_key_b64=pub_b64, api_base="")
    register_honors(app)

    registered_paths = {
        resource.canonical for resource in app.router.resources()
    }
    assert "/api/honors" in registered_paths
    assert "/api/honors/activate" in registered_paths
    assert "/api/honors/featured" in registered_paths
    assert "/api/honors/wall" in registered_paths

    token = sign_honors_token(
        {
            "id": "DF-0099",
            "name": "Keeper",
            "badges": ["world_weaver", "chronicler"],
            "iat": 1764300100,
        },
        private_key,
    )

    def _req(body=None, query=None):
        return _FakeRequest(app, body=body, query=query)

    resp = await honors_routes.api_honors_get(_req())
    assert resp.status == 200
    body = json.loads(resp.text)
    assert body["ok"] is True
    assert body["active"] is None
    assert len(body["catalog"]) >= 5

    bad = await honors_routes.api_honors_activate(_req({"token": "invalid"}))
    assert bad.status == 400
    bad_body = json.loads(bad.text)
    assert bad_body["ok"] is False

    ok = await honors_routes.api_honors_activate(_req({"token": token}))
    assert ok.status == 200
    ok_body = json.loads(ok.text)
    assert ok_body["active"]["name"] == "Keeper"

    feat = await honors_routes.api_honors_featured(_req({"badge_id": "chronicler"}))
    assert feat.status == 200
    feat_body = json.loads(feat.text)
    assert feat_body["active"]["featured_badge_id"] == "chronicler"

    wall = await honors_routes.api_honors_wall(_req(query={"badge": "chronicler", "q": "Keep"}))
    assert wall.status == 200
    wall_body = json.loads(wall.text)
    assert wall_body["total"] == 1
    assert wall_body["items"][0]["id"] == "DF-0099"

    deleted = await honors_routes.api_honors_clear(_req())
    assert deleted.status == 200
    del_body = json.loads(deleted.text)
    assert del_body["active"] is None


# ------------------------------------------------------------- owner-only routes


@pytest.mark.asyncio
async def test_honors_owner_gates_reject_seat_players(tmp_path: Path):
    private_key, pub_b64 = _generate_keypair()
    app = web.Application()
    service = HonorsService(tmp_path, public_key_b64=pub_b64, api_base="")
    app[HONORS_SERVICE_KEY] = service
    register_honors(app)

    token = sign_honors_token(
        {"id": "DF-0100", "name": "Host", "badges": ["pioneer"], "iat": 1764300000},
        private_key,
    )
    service.activate_token(token, owner_uid="GM-1")

    def _seat(body=None):
        return _FakeRequest(
            app,
            body=body,
            state={
                "owner_authenticated": False,
                ACCESS_PASSWORD_CONFIGURED_KEY: True,
                "user_id": "P2",
            },
        )

    activate = await honors_routes.api_honors_activate(_seat({"token": token}))
    assert activate.status == 403
    assert json.loads(activate.text)["error_code"] == "OWNER_REQUIRED"

    featured = await honors_routes.api_honors_featured(_seat({"badge_id": "pioneer"}))
    assert featured.status == 403

    cleared = await honors_routes.api_honors_clear(_seat())
    assert cleared.status == 403

    # The rejected calls left the credential untouched.
    assert service.get_state()["active"]["token"] == token

    # A seated player instead reads the token-free display projection.
    projected = await honors_routes.api_honors_get(_seat())
    assert projected.status == 200
    body = json.loads(projected.text)
    assert body["active"]["id"] == "DF-0100"
    assert body["active"]["name"] == "Host"
    assert body["active"]["badges"] == ["pioneer"]
    assert body["active"]["featured_badge_id"] == "pioneer"
    assert body["active"]["owner_uid"] == "GM-1"
    assert "token" not in body["active"]
    assert "note" not in body["active"]


@pytest.mark.asyncio
async def test_honors_owner_sees_token_and_backfills_owner_uid(tmp_path: Path):
    private_key, pub_b64 = _generate_keypair()
    app = web.Application()
    service = HonorsService(tmp_path, public_key_b64=pub_b64, api_base="")
    app[HONORS_SERVICE_KEY] = service
    register_honors(app)

    token = sign_honors_token(
        {"id": "DF-0110", "name": "Keeper", "badges": ["chronicler"], "iat": 1764300000},
        private_key,
    )
    # Activated before owner attribution existed: no owner_uid is recorded.
    service.activate_token(token)

    def _owner():
        return _FakeRequest(app, state={"owner_authenticated": True, "user_id": "GM-1"})

    owner_view = json.loads((await honors_routes.api_honors_get(_owner())).text)
    assert owner_view["active"]["token"] == token
    # The legacy store is backfilled on the first owner visit ...
    assert service.get_display_state()["active"]["owner_uid"] == "GM-1"
    # ... and persists for the seat projection.
    seat_view = json.loads(
        (
            await honors_routes.api_honors_get(
                _FakeRequest(
                    app,
                    state={
                        "owner_authenticated": False,
                        ACCESS_PASSWORD_CONFIGURED_KEY: True,
                        "user_id": "P2",
                    },
                )
            )
        ).text
    )
    assert seat_view["active"]["owner_uid"] == "GM-1"
    assert "token" not in seat_view["active"]

    # Activations from an owner device record the acting seat identity.
    other = sign_honors_token(
        {"id": "DF-0111", "name": "Second", "badges": ["pioneer"], "iat": 1764300100},
        private_key,
    )
    activated = await honors_routes.api_honors_activate(
        _FakeRequest(app, body={"token": other}, state={"owner_authenticated": True, "user_id": "GM-1"})
    )
    assert activated.status == 200
    assert service.get_state()["active"]["owner_uid"] == "GM-1"


@pytest.mark.asyncio
async def test_honors_open_local_mode_keeps_full_state(tmp_path: Path):
    """Without an access password every local request is treated as owner."""
    private_key, pub_b64 = _generate_keypair()
    app = web.Application()
    service = HonorsService(tmp_path, public_key_b64=pub_b64, api_base="")
    app[HONORS_SERVICE_KEY] = service
    register_honors(app)

    token = sign_honors_token(
        {"id": "DF-0120", "name": "Local", "badges": ["pioneer"], "iat": 1764300000},
        private_key,
    )

    def _local(body=None):
        # No access password configured: owner gate falls through.
        return _FakeRequest(app, body=body, state={"owner_authenticated": False})

    activated = await honors_routes.api_honors_activate(_local({"token": token}))
    assert activated.status == 200
    assert json.loads(activated.text)["active"]["token"] == token

    state = json.loads((await honors_routes.api_honors_get(_local())).text)
    assert state["active"]["token"] == token


# --------------------------------------------------------------- localized text


def test_builtin_badge_catalog_text_is_declared_in_both_catalogs():
    catalog = builtin_badge_catalog()
    assert [entry["id"] for entry in catalog] == [
        "pioneer",
        "world_weaver",
        "chronicler",
        "arcane_forger",
        "bug_hunter",
        "stargazer",
        "voyage_mark",
        "core_dev",
        "lantern_keeper",
    ]
    for entry in catalog:
        assert entry["category"] and entry["shape"] and entry["wall_mode"] and entry["theme"]
        for field in ("craft", "name", "subtitle", "description", "obtain_hint"):
            # A mistyped catalog key would silently drop the field instead of failing.
            assert set(entry[field]) == set(REQUIRED_LOCALES), (entry["id"], field)
            assert all(value.strip() and not value.startswith("webui.") for value in entry[field].values())
    assert catalog[0]["name"] == {"zh-CN": "先驱者", "en": "Pioneer"}
    stargazer = next(entry for entry in catalog if entry["id"] == "stargazer")
    assert stargazer["category"] == "community"
    assert stargazer["shape"] == "star"
    assert stargazer["wall_mode"] == "counter"
    assert stargazer["theme"] == "solaris"
    assert stargazer["name"] == {"zh-CN": "点星人", "en": "Stargazer"}


def test_every_credential_error_code_has_catalog_text():
    source = ast.parse(Path(honors_service.__file__).read_text(encoding="utf-8-sig"))
    codes = {
        node.args[0].value
        for node in ast.walk(source)
        if isinstance(node, ast.Call)
        and isinstance(node.func, ast.Name)
        and node.func.id == "HonorsTokenError"
        and node.args
        and isinstance(node.args[0], ast.Constant)
    }
    assert len(codes) >= 10, codes
    for code in sorted(codes):
        for language in REQUIRED_LOCALES:
            assert f"webui.services.honors.{code}" in catalog_keys(language), (code, language)


@pytest.mark.asyncio
async def test_honors_route_rejections_declare_codes_and_follow_request_language(tmp_path: Path):
    _private_key, pub_b64 = _generate_keypair()
    app = web.Application()
    app[HONORS_SERVICE_KEY] = HonorsService(tmp_path, public_key_b64=pub_b64, api_base="")
    register_honors(app)

    def _req(body=None, raw=None):
        return _FakeRequest(app, body=body, body_error=raw)

    async def _under(language: str, respond):
        token = set_request_language(language)
        try:
            return await respond()
        finally:
            reset_request_language(token)

    async def _reject_token():
        return await honors_routes.api_honors_activate(_req({"token": "not-a-credential"}))

    english = json.loads((await _under("en", _reject_token)).text)
    assert english["ok"] is False
    assert english["error_code"] == "honors_invalid_format"
    assert "code" not in english

    chinese = json.loads((await _under("zh-CN", _reject_token)).text)
    # The code is language-independent; only the rendered text changes.
    assert chinese["error_code"] == english["error_code"]
    assert chinese["error"] != english["error"]
    assert not chinese["error"].startswith("webui.")

    not_json = json.loads((await honors_routes.api_honors_featured(_req(raw="broken"))).text)
    assert not_json["error_code"] == "route_honors_body_must_be_json"

    not_object = json.loads((await honors_routes.api_honors_featured(_req(body=["chronicler"]))).text)
    assert not_object["error_code"] == "route_honors_body_must_be_json_object"

    unowned = json.loads((await honors_routes.api_honors_featured(_req({"badge_id": "chronicler"}))).text)
    assert unowned["error_code"] == "honors_not_activated"


# ------------------------------------------------------------ remote wall payload


def _serve_remote_wall(
    monkeypatch: pytest.MonkeyPatch,
    payload: object,
    *,
    status: int = 200,
    chunk_size: int = 7,
) -> list[str]:
    """Answer honors wall requests from ``payload``; no socket is ever opened.

    The body is delivered in small chunks, the way a real response arrives in
    several network segments, so every wall test also exercises the chunked
    read. (A single bounded ``read(n)`` returns only the first chunk.)
    """
    urls: list[str] = []
    body = (
        payload
        if isinstance(payload, bytes)
        else json.dumps(payload, ensure_ascii=False).encode("utf-8")
    )
    response_status = status
    served_chunks = max(1, (len(body) + chunk_size - 1) // chunk_size) if chunk_size > 0 else 1
    piece = len(body) if chunk_size <= 0 else chunk_size

    class FakeResponse:
        status = response_status

        async def __aenter__(self):
            return self

        async def __aexit__(self, *_args):
            return None

        class content:
            @staticmethod
            async def read(_limit: int = -1) -> bytes:
                # Mirrors aiohttp: only what is already buffered, i.e. one chunk.
                return body[:piece]

            @staticmethod
            async def iter_chunked(_size: int):
                for start in range(0, len(body), piece):
                    yield body[start:start + piece]

    assert served_chunks >= 1

    class FakeSession:
        def __init__(self, *, timeout):
            pass

        async def __aenter__(self):
            return self

        async def __aexit__(self, *_args):
            return None

        def get(self, url, params=None):
            urls.append(url)
            return FakeResponse()

    monkeypatch.setattr(honors_service.aiohttp, "ClientSession", FakeSession)
    return urls


@pytest.mark.asyncio
async def test_wall_proxies_campaigns_in_a_sanitized_shape(tmp_path: Path, monkeypatch: pytest.MonkeyPatch):
    _private_key, pub_b64 = _generate_keypair()
    urls = _serve_remote_wall(
        monkeypatch,
        {
            "total": 0,
            "campaigns": [
                {
                    "slug": "voyage-launch",
                    "badge_id": "voyage_mark",
                    "code": "DF-CUXP-A87D-M9NY",
                    "title_zh": "启航庆典",
                    "title_en": "Launch Celebration",
                    "summary_zh": "全服共庆新版本启航",
                    "summary_en": "Community launch celebration",
                    "expires_at": 1764500000,
                    "internal_note": "not part of the public shape",
                },
                # A comma-joined badge_id is split; blanks and invalid ids are dropped.
                {
                    "slug": "multi",
                    "badge_id": "voyage_mark, pioneer,,Bad ID",
                    "code": "DF-MULTI-0001",
                    "title_en": "Multi",
                    "expires_at": "1764500000",
                },
                # The normalized badge_ids array wins over badge_id; duplicates collapse.
                {
                    "slug": "normalized",
                    "badge_id": "ghost",
                    "badge_ids": ["pioneer", "Bad-ID", 7, "pioneer"],
                    "code": "DF-NORM-0001",
                    "expires_at": True,
                },
                # Non-text display fields arrive as empty strings; long text is capped.
                {"slug": "capped", "badge_id": "pioneer", "code": "DF-CAPPED-0001", "title_zh": 42, "title_en": "x" * 500},
                # Dropped: no valid badge id, an empty badge_ids array, a blank slug,
                # a missing code, or an entry that is not an object.
                {"slug": "no-badge", "badge_id": "Bad ID", "code": "DF-NONE-0001"},
                {"slug": "empty-ids", "badge_id": "pioneer", "badge_ids": [], "code": "DF-EMPTY-0001"},
                {"slug": "  ", "badge_id": "pioneer", "code": "DF-NOSLUG-0001"},
                {"slug": "no-code", "badge_id": "pioneer"},
                "junk",
                None,
            ],
        },
    )
    app = web.Application()
    app[HONORS_SERVICE_KEY] = HonorsService(tmp_path, public_key_b64=pub_b64, api_base="https://honors.example")
    register_honors(app)

    resp = await honors_routes.api_honors_wall(SimpleNamespace(app=app, query={}))
    assert resp.status == 200
    body = json.loads(resp.text)
    assert body["source"] == "remote"
    campaigns = body["campaigns"]
    assert [item["slug"] for item in campaigns] == ["voyage-launch", "multi", "normalized", "capped"]
    assert campaigns[0] == {
        "slug": "voyage-launch",
        "badge_id": "voyage_mark",
        "badge_ids": ["voyage_mark"],
        "code": "DF-CUXP-A87D-M9NY",
        "title_zh": "启航庆典",
        "title_en": "Launch Celebration",
        "summary_zh": "全服共庆新版本启航",
        "summary_en": "Community launch celebration",
        "expires_at": 1764500000,
    }
    assert campaigns[1]["badge_ids"] == ["voyage_mark", "pioneer"]
    assert campaigns[1]["badge_id"] == "voyage_mark,pioneer"
    assert campaigns[1]["expires_at"] is None
    assert campaigns[2]["badge_ids"] == ["pioneer"]
    assert campaigns[2]["badge_id"] == "pioneer"
    assert campaigns[2]["expires_at"] is None
    assert campaigns[3]["title_zh"] == ""
    assert len(campaigns[3]["title_en"]) == 120

    # Campaigns ride along in the cached wall payload: a second read does not refetch.
    cached = await app[HONORS_SERVICE_KEY].fetch_wall()
    assert cached["campaigns"] == campaigns
    assert urls == ["https://honors.example/api/honors"]


@pytest.mark.asyncio
async def test_wall_proxies_codeless_self_claim_campaigns(tmp_path: Path, monkeypatch: pytest.MonkeyPatch):
    _private_key, pub_b64 = _generate_keypair()
    _serve_remote_wall(
        monkeypatch,
        {
            "total": 0,
            "campaigns": [
                {
                    "slug": "self_claim_pioneer",
                    "badge_id": "pioneer",
                    "badge_ids": ["pioneer"],
                    "code": "",
                    "claim": True,
                    "title_zh": "先驱者限时领取",
                    "title_en": "Pioneer Limited-Time Claim",
                    "summary_zh": "完成人机验证即可直接领取。",
                    "summary_en": "Pass human check to claim directly.",
                    "expires_at": 1798761599,
                },
                {"slug": "missing-code-not-claim", "badge_id": "pioneer", "code": "", "claim": False},
            ],
        },
    )
    service = HonorsService(tmp_path, public_key_b64=pub_b64, api_base="https://honors.example")
    wall = await service.fetch_wall()
    assert len(wall["campaigns"]) == 1
    assert wall["campaigns"][0]["slug"] == "self_claim_pioneer"
    assert wall["campaigns"][0]["claim"] is True
    assert wall["campaigns"][0]["code"] == ""


@pytest.mark.asyncio
async def test_wall_body_is_read_across_network_segments(tmp_path: Path, monkeypatch: pytest.MonkeyPatch):
    """Regression: a bounded ``read(n)`` returned only the first buffered chunk,
    so every real wall response (which arrives in several segments) failed to
    parse and silently fell back offline."""
    _private_key, pub_b64 = _generate_keypair()
    # Served in 7-byte pieces: dozens of reads for this body.
    _serve_remote_wall(
        monkeypatch,
        {
            "total": 3,
            "items": [{"holder_id": f"DF-{index:04d}", "display_name": "名字" * 12} for index in range(3)],
        },
    )
    app = web.Application()
    app[HONORS_SERVICE_KEY] = HonorsService(tmp_path, public_key_b64=pub_b64, api_base="https://honors.example")
    register_honors(app)

    resp = await honors_routes.api_honors_wall(SimpleNamespace(app=app, query={}))
    body = json.loads(resp.text)
    assert body["source"] == "remote"
    assert body["total"] == 3
    assert [item["holder_id"] for item in body["items"]] == ["DF-0000", "DF-0001", "DF-0002"]
    assert body["items"][2]["display_name"] == "名字" * 12


@pytest.mark.asyncio
async def test_wall_body_over_the_cap_falls_back_offline(tmp_path: Path, monkeypatch: pytest.MonkeyPatch):
    _private_key, pub_b64 = _generate_keypair()
    _serve_remote_wall(monkeypatch, {"total": 1, "items": [], "padding": "x" * 5000})
    monkeypatch.setattr(honors_service, "_MAX_WALL_BODY_BYTES", 1024)
    app = web.Application()
    app[HONORS_SERVICE_KEY] = HonorsService(tmp_path, public_key_b64=pub_b64, api_base="https://honors.example")
    register_honors(app)

    resp = await honors_routes.api_honors_wall(SimpleNamespace(app=app, query={}))
    body = json.loads(resp.text)
    assert resp.status == 200
    assert body["source"] == "offline"
    assert body["reason"] == "remote_unavailable"


@pytest.mark.asyncio
async def test_honors_owner_identity_survives_previewing_a_seat(tmp_path: Path):
    """The plaque belongs to the owner, not to the seat the host is previewing."""
    private_key, pub_b64 = _generate_keypair()
    app = web.Application()
    service = HonorsService(tmp_path, public_key_b64=pub_b64, api_base="")
    app[HONORS_SERVICE_KEY] = service
    register_honors(app)

    token = sign_honors_token(
        {"id": "DF-0130", "name": "Host", "badges": ["pioneer"], "iat": 1764300000},
        private_key,
    )
    # Activated before owner attribution existed: no owner_uid is recorded.
    service.activate_token(token)

    # The access middleware acts as the previewed seat in ``user_id`` and keeps
    # the owner's own uid in ``viewer_user_id`` / ``session_user_id``.
    previewing = {
        "owner_authenticated": True,
        "user_id": "P2",
        "viewer_user_id": "GM-1",
        "session_user_id": "GM-1",
    }
    await honors_routes.api_honors_get(_FakeRequest(app, state=dict(previewing)))
    assert service.get_display_state()["active"]["owner_uid"] == "GM-1"

    other = sign_honors_token(
        {"id": "DF-0131", "name": "Second", "badges": ["pioneer"], "iat": 1764300100},
        private_key,
    )
    activated = await honors_routes.api_honors_activate(
        _FakeRequest(app, body={"token": other}, state=dict(previewing))
    )
    assert activated.status == 200
    assert service.get_state()["active"]["owner_uid"] == "GM-1"


@pytest.mark.asyncio
async def test_wall_without_remote_campaigns_reports_an_empty_list(tmp_path: Path, monkeypatch: pytest.MonkeyPatch):
    _private_key, pub_b64 = _generate_keypair()
    local = HonorsService(tmp_path, public_key_b64=pub_b64, api_base="")
    assert (await local.fetch_wall())["campaigns"] == []

    service = HonorsService(tmp_path, public_key_b64=pub_b64, api_base="https://honors.example")
    _serve_remote_wall(monkeypatch, {})
    assert (await service.fetch_wall())["campaigns"] == []
    _serve_remote_wall(monkeypatch, {"campaigns": "not a list"})
    assert (await service.fetch_wall(refresh=True))["campaigns"] == []

    _serve_remote_wall(monkeypatch, {}, status=503)
    unavailable = await service.fetch_wall(refresh=True)
    assert unavailable["source"] == "offline"
    assert unavailable["reason"] == "remote_unavailable"
    assert unavailable["campaigns"] == []


# ------------------------------------------------------- hide_when_locked badge


def test_only_core_dev_is_hidden_while_locked(tmp_path: Path):
    _private_key, pub_b64 = _generate_keypair()
    state = HonorsService(tmp_path, public_key_b64=pub_b64, api_base="").get_state()
    assert [entry["id"] for entry in state["catalog"] if entry.get("hide_when_locked")] == ["core_dev"]


@pytest.mark.asyncio
async def test_remote_catalog_without_the_flag_keeps_the_builtin_one(tmp_path: Path, monkeypatch: pytest.MonkeyPatch):
    _private_key, pub_b64 = _generate_keypair()
    remote_catalog = [
        {key: value for key, value in entry.items() if key != "hide_when_locked"}
        for entry in builtin_badge_catalog()
    ]
    _serve_remote_wall(monkeypatch, {"catalog": remote_catalog})
    service = HonorsService(tmp_path, public_key_b64=pub_b64, api_base="https://honors.example")

    wall = await service.fetch_wall()

    assert wall["source"] == "remote"
    assert [entry["id"] for entry in wall["catalog"] if entry.get("hide_when_locked")] == ["core_dev"]
