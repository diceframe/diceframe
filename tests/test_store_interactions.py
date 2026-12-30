"""Contract tests for store-owner service and one DiceFrame backend per device."""
import json
import sqlite3
from contextlib import closing
from types import SimpleNamespace
from urllib.parse import urlsplit
from unittest.mock import Mock

from aiohttp import ClientConnectionError, web
from aiohttp.test_utils import TestClient, TestServer
import pytest

from scripts.serve_content_store import create_store_app
from src.plugin_host.store_catalog import parse_store
from src.webui.routes.auth import ACCESS_PASSWORD_CONFIGURED_KEY
from src.webui.routes.content_stores import register
from src.webui.services.content_stores import ContentStores
from test_content_stores import catalog, item, pack

ORIGIN = "https://demo.example.org/"
HEADERS = {"X-TRPG-Confirm": "true"}
FEATURES = ("likes", "ratings", "favorites")
DECLARATION = {
    "protocol": 1, "base_path": "api/v1/", "privacy_path": "privacy",
    "features": list(FEATURES),
}


@pytest.mark.parametrize("change", [
    {"protocol": 2}, {"base_path": "//elsewhere.example.org/"},
    {"base_path": "../api/"}, {"base_path": "%2e%2e/api/"},
    {"privacy_path": "https://attacker.example.org/"}, {"base_path": "api/index?target=x/"},
    {"privacy_path": "api\\privacy"},
])
def test_invalid_capability_leaves_catalog_readable(change):
    raw = json.loads(catalog(item(pack())))
    raw["interactions"] = DECLARATION | change
    assert "interactions" not in parse_store(json.dumps(raw).encode())


@pytest.fixture
def publish(tmp_path):
    root = tmp_path / "publish"
    (root / "packs").mkdir(parents=True)
    payload = pack()
    (root / "packs/a.dfplugin").write_bytes(payload)
    (root / "store.json").write_bytes(catalog(item(payload)))
    return root


def test_store_database_must_be_outside_published_directory(publish):
    with pytest.raises(ValueError):
        create_store_app(publish, publish / "private.sqlite3")


async def app_client(root, fetch, request, origin=ORIGIN):
    stores = ContentStores(root, Mock(**{"store_state.return_value": "install"}), Mock(),
                           fetch=fetch, interaction_request=request)
    preview = await stores.preview(origin + "store.json")
    subscription = await stores.add(preview["url"], preview["digest"])

    @web.middleware
    async def local_mode(request, handler):
        request[ACCESS_PASSWORD_CONFIGURED_KEY] = False
        return await handler(request)

    app = web.Application(middlewares=[local_mode])
    app["api"] = SimpleNamespace(content_stores=stores)
    register(app)
    return TestClient(TestServer(app)), subscription["id"]


async def call(client, store_id, action, status=200, **body):
    response = await client.post(
        "/api/modules/stores/" + action, headers=HEADERS, json={"store_id": store_id, **body},
    )
    result = await response.json()
    assert response.status == status, result
    assert "token" not in result
    return result


@pytest.mark.asyncio
async def test_public_stats_and_paired_interactions_through_owner_routes(tmp_path, publish):
    book = "demo-pack"
    app = create_store_app(publish, tmp_path / "private" / "store.sqlite")
    async with TestClient(TestServer(app)) as remote:
        observed = []
        artifact = await remote.get("/packs/a.dfplugin")
        assert artifact.status == 200 and await artifact.read() == (publish / "packs/a.dfplugin").read_bytes()
        assert (await remote.get("/private/store.sqlite")).status == 404

        async def fetch(url, **kwargs):
            response = await remote.get(urlsplit(url).path)
            assert response.status == 200
            return await response.read()

        async def request(method, url, *, token=None, body=None):
            assert url.startswith(ORIGIN + "api/v1/")
            headers = {"Authorization": f"Bearer {token}"} if token else {}
            observed.append((method, urlsplit(url).path, bool(token)))
            response = await remote.request(method, urlsplit(url).path, headers=headers, json=body)
            return response.status, await response.json()

        client_a, a = await app_client(tmp_path / "device-a", fetch, request)
        client_b, b = await app_client(tmp_path / "device-b", fetch, request)
        async with client_a, client_b:
            browse = await call(client_a, a, "browse")
            assert browse["interactions"]["privacy_url"] == ORIGIN + "privacy"
            assert not observed

            denied = await client_a.post("/api/modules/stores/interaction-connect?share=1",
                                         headers=HEADERS, json={"store_id": a, "accepted": True})
            assert denied.status == 403 and not observed
            await call(client_a, a, "interaction-connect", status=400, accepted=False)
            assert not observed

            result = await call(client_a, a, "interaction-status")
            assert result["connected"] is False and result["stats"][book]["likes"] == 0
            assert all(not row[2] for row in observed)
            result = await call(client_a, a, "interaction-connect", accepted=True)
            assert result["connected"] is True and result["favorites_enabled"] is False
            assert result["favorites"] is None

            for _ in range(2):
                result = await call(client_a, a, "interaction-like", id=book, liked=True)
                assert result["stats"]["likes"] == 1 and result["personal"]["liked"]
            result = await call(client_a, a, "interaction-like", id=book, liked=False)
            assert result["stats"]["likes"] == 0 and not result["personal"]["liked"]
            for score in [3, 5, None]:
                result = await call(client_a, a, "interaction-rating", id=book, stars=score)
                assert result["stats"]["rating_count"] == int(score is not None)
                assert result["stats"]["rating_average"] == score
            await call(client_a, a, "interaction-rating", status=400, id=book, stars=True)

            result = await call(client_a, a, "interaction-pair")
            pair_code = result["pair_code"]
            await call(client_b, b, "interaction-connect", accepted=True, pair_code=pair_code)
            direct_replay = await remote.post("/api/v1/session", json={"pair_code": pair_code.split(".")[1]})
            assert direct_replay.status == 401

            await call(client_a, a, "interaction-favorite", status=400, id=book, favorite=True, revision=0)
            for client, store_id in ((client_a, a), (client_b, b)):
                result = await call(client, store_id, "interaction-favorites", enabled=True)
                assert result["favorites"] == {"ids": [], "revision": 0}

            result = await call(client_a, a, "interaction-favorite", id=book, favorite=True, revision=0)
            assert result["favorites"] == {"ids": [book], "revision": 1}
            result = await call(client_a, a, "interaction-favorite", id=book, favorite=True, revision=0)
            assert result["favorites"] == {"ids": [book], "revision": 1}
            result = await call(client_b, b, "interaction-favorite", status=409, id=book, favorite=False, revision=0)
            assert result["error_code"] == "store_sync_conflict"
            assert result["favorites"] == {"ids": [book], "revision": 1}
            result = await call(client_b, b, "interaction-status")
            assert result["favorites"] == {"ids": [book], "revision": 1}
            result = await call(client_b, b, "interaction-favorite", id=book, favorite=False, revision=1)
            assert result["favorites"] == {"ids": [], "revision": 2}

            result = await call(client_b, b, "interaction-favorites", enabled=False)
            assert result["favorites"] is None
            before = len(observed)
            result = await call(client_b, b, "interaction-status")
            assert result["favorites"] is None
            assert all(path != "/api/v1/favorites" for _, path, _ in observed[before:])
            await call(client_b, b, "interaction-disconnect")
            result = await call(client_b, b, "interaction-status")
            assert not result["connected"]
            pair_code = (await call(client_a, a, "interaction-pair"))["pair_code"]
            await call(client_b, b, "interaction-connect", accepted=True, pair_code=pair_code)
            await call(client_a, a, "interaction-like", id=book, liked=True)
            await call(client_a, a, "interaction-delete", confirmed=True)
            invalid = await call(client_b, b, "interaction-like", id=book, liked=True, status=409)
            assert invalid["error_code"] == "store_unauthorized"
            result = await call(client_b, b, "interaction-status")
            assert result["stats"][book]["likes"] == 0 and not result["connected"]


@pytest.mark.asyncio
async def test_static_and_offline_paths_have_no_implicit_writes(tmp_path, publish):
    activity = DECLARATION.copy()
    calls = []

    async def fetch(url, **kwargs):
        raw = json.loads((publish / "store.json").read_bytes())
        if activity:
            raw["interactions"] = activity
        return json.dumps(raw).encode()

    async def request(method, url, **params):
        calls.append((method, url, params))
        raise ClientConnectionError

    client, store = await app_client(tmp_path / "instance", fetch, request)
    async with client:
        browse = await call(client, store, "browse")
        assert browse["interactions"]["features"] == list(FEATURES)
        await call(client, store, "interaction-status", status=502)
        assert len((await call(client, store, "browse"))["entries"]) == 1
        assert len(calls) == 1 and calls[0][0] == "GET"
        activity.clear()
        browse = await call(client, store, "browse")
        assert "interactions" not in browse
        await call(client, store, "interaction-connect", status=400, accepted=True)
        assert len(calls) == 1


@pytest.mark.asyncio
async def test_origin_change_deactivation_and_offline_cleanup(tmp_path, publish):
    declarations = {"a": DECLARATION, "b": DECLARATION}
    calls = []
    offline = False

    async def fetch(url, **kwargs):
        raw = json.loads((publish / "store.json").read_bytes())
        raw["interactions"] = declarations[urlsplit(url).path.split("/")[1]]
        return json.dumps(raw).encode()

    async def request(method, url, *, token=None, body=None):
        calls.append((method, url, token))
        if offline:
            raise ClientConnectionError
        if url.endswith("/session"):
            return 200, {"token": "a" * 43}
        if url.endswith("/favorites"):
            return 200, {"favorites": {"ids": [], "revision": 0}}
        if url.endswith("/pair"):
            return 200, {"pair_code": "a" * 24, "expires_in": 600}
        return 200, {"protocol": 1, "features": list(FEATURES), "stats": {}, "personal": {}}

    client, a = await app_client(tmp_path / "device", fetch, request, ORIGIN + "a/")
    async with client:
        b_preview = await call(client, a, "preview", url=ORIGIN + "b/store.json")
        b = (await call(client, a, "add", **b_preview))["id"]
        await call(client, a, "interaction-connect", accepted=True)
        await call(client, a, "interaction-favorites", enabled=True)
        code = (await call(client, a, "interaction-pair"))["pair_code"]
        before_pair = len(calls)
        wrong_pair = await call(client, b, "interaction-connect", status=400, accepted=True, pair_code=code)
        assert wrong_pair["error_code"] == "store_wrong_pair_store" and len(calls) == before_pair
        assert (tmp_path / "device/_marketplace/content-store-credentials.json").is_file()
        assert (await call(client, a, "list"))["stores"][0]["interaction_connected"]
        assert not (await call(client, b, "interaction-status"))["connected"]
        assert calls[-1] == ("GET", ORIGIN + "b/api/v1/status", None)
        before = len(calls)
        declarations["a"] = DECLARATION | {"base_path": "moved/"}
        changed = await call(client, a, "interaction-status", status=409)
        assert changed["error_code"] == "store_interaction_changed" and len(calls) == before
        offline = True
        declarations["a"] = None
        assert (await call(client, a, "browse"))["interaction_connected"]
        await call(client, a, "interaction-favorites", enabled=False)
        assert len(calls) == before
        await call(client, a, "remove", status=409)
        await call(client, a, "interaction-disconnect", status=502)
        assert calls[-1] == ("DELETE", ORIGIN + "a/api/v1/session", "a" * 43)
        await call(client, a, "remove", forget=True)
        assert not json.loads((tmp_path / "device/_marketplace/content-store-credentials.json").read_bytes())


@pytest.mark.asyncio
async def test_store_restart_preserves_reactions_and_enforces_feature_flags(tmp_path, publish):
    database = tmp_path / "private" / "store.sqlite"
    async with TestClient(TestServer(create_store_app(publish, database, features=("likes",)))) as remote:
        issued = await remote.post("/api/v1/session", json={})
        assert issued.headers["Cache-Control"] == "no-store"
        token = (await issued.json())["token"]
        headers = {"Authorization": f"Bearer {token}"}
        disabled = await remote.put("/api/v1/packages/demo-pack/rating", json={"stars": 5}, headers=headers)
        assert disabled.status == 404
        rated = await remote.put("/api/v1/packages/demo-pack/like", json={"liked": True}, headers=headers)
        assert rated.status == 200
    with closing(sqlite3.connect(database)) as db:
        assert token not in "\n".join(db.iterdump())
    async with TestClient(TestServer(create_store_app(publish, database, features=("likes",)))) as remote:
        public = await (await remote.get("/api/v1/status")).json()
        private = await (await remote.get("/api/v1/status", headers=headers)).json()
        assert public["features"] == ["likes"]
        assert public["stats"]["demo-pack"] == {"likes": 1}
        assert public["personal"] == {}
        assert private["personal"]["demo-pack"] == {"liked": True}


@pytest.mark.asyncio
async def test_client_votes_with_intersection_of_advertised_and_available_features(tmp_path, publish):
    app = create_store_app(publish, tmp_path / "private" / "store.sqlite", features=("likes",))
    async with TestClient(TestServer(app)) as remote:
        observed = []

        async def fetch(url, **kwargs):
            raw = json.loads((publish / "store.json").read_bytes())
            raw["interactions"] = DECLARATION  # The CDN still serves the full, earlier feature set.
            return json.dumps(raw).encode()

        async def request(method, url, *, token=None, body=None):
            path = urlsplit(url).path
            headers = {"Authorization": f"Bearer {token}"} if token else {}
            observed.append((method, path))
            response = await remote.request(method, path, headers=headers, json=body)
            return response.status, await response.json()

        client, store = await app_client(tmp_path / "device", fetch, request)
        async with client:
            connected = await call(client, store, "interaction-connect", accepted=True)
            assert connected["features"] == ["likes"]
            vote = await call(client, store, "interaction-like", id="demo-pack", liked=True)
            assert vote["stats"] == {"likes": 1}
            for action, body in [
                ("interaction-rating", {"id": "demo-pack", "stars": 4}),
                ("interaction-favorites", {"enabled": True}),
                ("interaction-favorite", {"id": "demo-pack", "favorite": True, "revision": 0}),
            ]:
                before = len(observed)
                blocked = await call(client, store, action, status=400, **body)
                assert blocked["error_code"] == "store_interaction_unavailable"
                assert all(path == "/api/v1/status" and method == "GET" for method, path in observed[before:])


@pytest.mark.asyncio
@pytest.mark.parametrize("pairing", [False, True])
async def test_saved_identity_is_reported_connected_if_personal_read_times_out(tmp_path, publish, pairing):
    app = create_store_app(publish, tmp_path / "private" / "store.sqlite")
    async with TestClient(TestServer(app)) as remote:
        observed = []
        fail_next_personal_status = False

        async def fetch(url, **kwargs):
            response = await remote.get(urlsplit(url).path)
            return await response.read()

        async def request(method, url, *, token=None, body=None):
            nonlocal fail_next_personal_status
            path = urlsplit(url).path
            observed.append((method, path, bool(token)))
            if token and path == "/api/v1/status" and fail_next_personal_status:
                fail_next_personal_status = False
                raise TimeoutError
            headers = {"Authorization": f"Bearer {token}"} if token else {}
            response = await remote.request(method, path, headers=headers, json=body)
            return response.status, await response.json()

        original, original_id = await app_client(tmp_path / "original", fetch, request)
        client, store = await app_client(tmp_path / "device", fetch, request)
        async with original, client:
            pair_code = None
            if pairing:
                await call(original, original_id, "interaction-connect", accepted=True)
                await call(original, original_id, "interaction-like", id="demo-pack", liked=True)
                pair_code = (await call(original, original_id, "interaction-pair"))["pair_code"]
            fail_next_personal_status = True
            connected = await call(client, store, "interaction-connect", accepted=True, pair_code=pair_code)
            assert connected["connected"] and connected["personal_unavailable"] is True
            assert connected["stats"]["demo-pack"]["likes"] == int(pairing)
            assert connected["personal"] == {} and connected["favorites"] is None
            assert (await call(client, store, "browse"))["interaction_connected"]
            current = await call(client, store, "interaction-status")
            assert current["connected"] and not current.get("personal_unavailable")
            assert current["personal"].get("demo-pack", {}).get("liked", False) is pairing
            assert sum(method == "POST" and path == "/api/v1/session" for method, path, _ in observed) == 1 + pairing


@pytest.mark.asyncio
async def test_corrupt_credentials_allow_forget_remove_and_disconnect(tmp_path, publish):
    async def fetch(url, **kwargs):
        raw = json.loads((publish / "store.json").read_bytes())
        raw["interactions"] = DECLARATION
        return json.dumps(raw).encode()

    async def request(method, url, **kwargs):
        return 200, {}

    client, store_id = await app_client(tmp_path / "device", fetch, request)
    cred_path = tmp_path / "device/_marketplace/content-store-credentials.json"
    cred_path.parent.mkdir(parents=True, exist_ok=True)
    cred_path.write_text("{corrupt-json", encoding="utf-8")
    async with client:
        await call(client, store_id, "interaction-disconnect", forget=True)
        assert not cred_path.exists()
        assert list(cred_path.parent.glob("content-store-credentials.json.corrupt-*"))
        cred_path.write_text(json.dumps({store_id: "bad-record"}), encoding="utf-8")
        await call(client, store_id, "remove", forget=True)
        assert not json.loads(cred_path.read_text(encoding="utf-8"))


@pytest.mark.asyncio
async def test_slow_store_interaction_does_not_block_other_store_remove(tmp_path, publish):
    import asyncio
    started = asyncio.Event()
    release = asyncio.Event()

    async def fetch(url, **kwargs):
        raw = json.loads((publish / "store.json").read_bytes())
        raw["interactions"] = DECLARATION
        return json.dumps(raw).encode()

    async def request(method, url, **kwargs):
        if "/a/" in url:
            started.set()
            await release.wait()
        return 200, {"protocol": 1, "features": list(FEATURES), "stats": {}, "personal": {}}

    client, a = await app_client(tmp_path / "device", fetch, request, ORIGIN + "a/")
    async with client:
        b_prev = await call(client, a, "preview", url=ORIGIN + "b/store.json")
        b = (await call(client, a, "add", **b_prev))["id"]
        slow = asyncio.create_task(call(client, a, "interaction-status"))
        await started.wait()
        # Removing store B or forgetting store A must not wait on store A's slow HTTP call.
        await asyncio.wait_for(call(client, b, "remove", forget=True), timeout=1.0)
        await asyncio.wait_for(call(client, a, "interaction-disconnect", forget=True), timeout=1.0)
        release.set()
        await slow


@pytest.mark.asyncio
async def test_store_server_wal_disconnect_401_privacy_and_catalog_cache(tmp_path, publish):
    from scripts.serve_content_store import PublishedStore
    from src.plugin_host.store_activity import ActivityError, StoreActivity

    db_path = tmp_path / "private" / "store.sqlite"
    activity = StoreActivity(db_path, max_identities=1)
    with closing(sqlite3.connect(db_path)) as db:
        assert db.execute("PRAGMA journal_mode").fetchone()[0].lower() == "wal"
    activity.connect()
    with pytest.raises(ActivityError) as full:
        activity.connect()
    assert full.value.status == 429
    with pytest.raises(ActivityError) as missing:
        activity.disconnect("x" * 43)
    assert missing.value.status == 401

    bad_privacy = tmp_path / "bad.txt"
    bad_privacy.write_bytes(b"\xff\xfe")
    app = create_store_app(publish, db_path, privacy_file=bad_privacy, trusted_proxies=("127.0.0.1",))
    async with TestClient(TestServer(app)) as remote:
        assert (await remote.get("/privacy")).status == 503
        assert (await remote.get("/store.json")).status == 200
    bad_privacy.write_bytes(b"a" * (64 * 1024 + 1))
    app2 = create_store_app(publish, db_path, privacy_file=bad_privacy)
    async with TestClient(TestServer(app2)) as remote:
        assert (await remote.get("/privacy")).status == 503

    store = PublishedStore(publish, db_path, FEATURES, None, trusted_proxies=("10.0.0.1",))
    first = store.catalog()
    second = store.catalog()
    assert first is second
    req_trusted = SimpleNamespace(remote="10.0.0.1", headers={"X-Forwarded-For": "203.0.113.5, 10.0.0.1"})
    req_untrusted = SimpleNamespace(remote="198.51.100.7", headers={"X-Forwarded-For": "203.0.113.5"})
    assert store._client_key(req_trusted) == "203.0.113.5"
    assert store._client_key(req_untrusted) == "198.51.100.7"
