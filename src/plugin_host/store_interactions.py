"""Owner opt-in and isolated third-party store sessions."""
from __future__ import annotations

import asyncio
import hashlib
import json
import os
import re
import tempfile
import time
from pathlib import Path
from urllib.parse import urljoin

import aiohttp

from src.net.store_downloads import request_store_json
from src.plugin_host.manifest_validation import valid_plugin_id
from src.plugin_host.store_catalog import StoreError

_TOKEN = re.compile(r"[A-Za-z0-9_-]{43}")
_PAIR_CODE = re.compile(r"[A-Za-z0-9_-]{24}")
_COUNTER_MAX = 2**53 - 1
_CONFLICT_CODES = {"devices_full", "favorites_full", "sync_conflict"}
_WRITE_FEATURES = {
    "interaction-like": "likes",
    "interaction-rating": "ratings",
    "interaction-favorites": "favorites",
    "interaction-favorite": "favorites",
}


class StoreInteractionError(StoreError):
    def __init__(self, reason, status=400, **details):
        super().__init__(reason)
        self.status = status
        self.details = details


def project_interactions(index_url, declaration):
    return {
        "protocol": 1, "features": declaration["features"],
        "privacy_url": urljoin(index_url, declaration["privacy_path"]),
    }


def _integer(value):
    return type(value) is int and 0 <= value <= _COUNTER_MAX


def _package(value):
    return isinstance(value, str) and len(value) <= 128 and valid_plugin_id(value)


def _pair_prefix(base):
    return hashlib.sha256(base.encode("ascii")).hexdigest()[:16] + "."


def _snapshot(raw):
    if not isinstance(raw, dict) or not _integer(raw.get("revision")):
        raise StoreInteractionError("fetch", 502)
    ids = raw.get("ids")
    if (not isinstance(ids, list) or len(ids) > 2000 or not all(map(_package, ids))
            or len(ids) != len(set(ids))):
        raise StoreInteractionError("fetch", 502)
    return {"revision": raw["revision"], "ids": ids}


def _stats(raw, features):
    if not isinstance(raw, dict):
        raise StoreInteractionError("fetch", 502)
    result = {}
    if "likes" in features:
        if not _integer(raw.get("likes")):
            raise StoreInteractionError("fetch", 502)
        result["likes"] = raw["likes"]
    if "ratings" in features:
        count, average = raw.get("rating_count"), raw.get("rating_average")
        if (not _integer(count) or (count == 0 and average is not None)
                or (count > 0 and (type(average) not in (float, int) or not 1 <= average <= 5))):
            raise StoreInteractionError("fetch", 502)
        result.update(rating_count=count, rating_average=average)
    return result


def _personal(raw):
    if not isinstance(raw, dict):
        raise StoreInteractionError("fetch", 502)
    liked, rating = raw.get("liked", False), raw.get("rating")
    if type(liked) is not bool or (rating is not None and (type(rating) is not int or not 1 <= rating <= 5)):
        raise StoreInteractionError("fetch", 502)
    return {"liked": liked, "rating": rating}


class StoreInteractions:
    def __init__(self, data_dir: Path, lookup, catalog, lock, *, request=request_store_json):
        # This host-bound directory is excluded from full-instance backup/restore.
        self.path = data_dir / "_marketplace" / "content-store-credentials.json"
        self.lookup = lookup
        self.catalog = catalog
        # Short critical-section lock ONLY for local store/credential JSON reads and writes.
        self.lock = lock
        self._store_locks: dict[str, asyncio.Lock] = {}
        self.request = request

    def _store_lock(self, store_id: str) -> asyncio.Lock:
        lock = self._store_locks.get(store_id)
        if lock is None:
            lock = self._store_locks[store_id] = asyncio.Lock()
        return lock

    def _quarantine_corrupt_credentials(self) -> None:
        if not self.path.exists():
            return
        corrupt = self.path.with_name(f"{self.path.name}.corrupt-{time.time_ns()}")
        try:
            self.path.replace(corrupt)
        except OSError:
            self.path.unlink(missing_ok=True)

    def _records(self):
        if not self.path.exists():
            return {}
        try:
            data = json.loads(self.path.read_text(encoding="utf-8"))
        except (OSError, ValueError) as exc:
            raise StoreInteractionError("credentials", 500) from exc
        if not isinstance(data, dict):
            raise StoreInteractionError("credentials", 500)
        return data

    def _save(self, records):
        self.path.parent.mkdir(parents=True, exist_ok=True)
        fd, temporary = tempfile.mkstemp(dir=self.path.parent, prefix=".content-store-")
        try:
            with os.fdopen(fd, "w", encoding="utf-8") as file:
                json.dump(records, file, ensure_ascii=False)
                file.flush()
                os.fsync(file.fileno())
            Path(temporary).replace(self.path)
        finally:
            Path(temporary).unlink(missing_ok=True)

    def flags(self, store_ids):
        try:
            records = self._records()
        except StoreInteractionError:
            # Invalid session data must not make the static catalog unusable.
            records = {}
        return {
            store_id: {
                "interaction_connected": isinstance(records.get(store_id), dict),
                "interaction_sync_enabled": (
                    isinstance(records.get(store_id), dict) and records[store_id].get("favorites_enabled") is True
                ),
            }
            for store_id in store_ids
        }

    def prepare_remove(self, store_id, *, forget=False):
        if forget is True:
            try:
                records = self._records()
            except StoreInteractionError:
                self._quarantine_corrupt_credentials()
                return
            if store_id in records:
                del records[store_id]
                self._save(records)
            return
        records = self._records()
        if store_id in records:
            raise StoreInteractionError("disconnect_required", 409)

    async def _call(self, method, base, path, *, token=None, body=None):
        try:
            code, result = await self.request(method, base + path, token=token, body=body)
        except (aiohttp.ClientError, OSError, ValueError, TimeoutError, RecursionError) as exc:
            raise StoreInteractionError("fetch", 502) from exc
        if code == 200:
            if isinstance(result, dict):
                return result
            raise StoreInteractionError("fetch", 502)
        if code == 401:
            raise StoreInteractionError("unauthorized", 409)
        if code == 429:
            raise StoreInteractionError("rate_limited", 429)
        if code == 404:
            raise StoreInteractionError("interaction_unavailable", 400)
        reason = result.get("error") if isinstance(result, dict) else None
        if code == 409 and isinstance(reason, str) and reason in _CONFLICT_CODES:
            details = {"favorites": _snapshot(result.get("favorites"))} if reason == "sync_conflict" else {}
            raise StoreInteractionError(reason, 409, **details)
        raise StoreInteractionError("fetch", 502)

    async def _negotiate(self, base, declared, token):
        raw = await self._call("GET", base, "status", token=token)
        if type(raw.get("protocol")) is not int or raw["protocol"] != 1 or not isinstance(raw.get("features"), list):
            raise StoreInteractionError("interaction_unavailable")
        features = [feature for feature in declared if feature in raw["features"]]
        if not features:
            raise StoreInteractionError("interaction_unavailable")
        return raw, features

    async def _status(self, base, declared, entries, record=None):
        token = record["token"] if record else None
        raw, features = await self._negotiate(base, declared, token)
        stats, personal = raw.get("stats"), raw.get("personal")
        if not isinstance(stats, dict) or not isinstance(personal, dict):
            raise StoreInteractionError("fetch", 502)
        enabled = bool(record and record.get("favorites_enabled") is True and "favorites" in features)
        favorites = await self._favorites(base, token) if enabled else None
        return {
            "connected": record is not None, "features": features, "favorites_enabled": enabled,
            "stats": {package: _stats(stats[package], features) for package in entries if package in stats},
            "personal": {package: _personal(personal[package]) for package in entries
                         if token and package in personal},
            "favorites": favorites,
        }

    async def _favorites(self, base, token):
        raw = await self._call("GET", base, "favorites", token=token)
        return _snapshot(raw.get("favorites"))

    async def _connect(self, base, privacy, declared, entries, body, store_id, url):
        pair_code = body.get("pair_code")
        if body.get("accepted") is not True:
            raise StoreInteractionError("bad_interaction")
        if pair_code is not None:
            prefix = _pair_prefix(base)
            if not isinstance(pair_code, str) or not pair_code.startswith(prefix):
                raise StoreInteractionError("wrong_pair_store")
            pair_code = pair_code[len(prefix):]
            if not _PAIR_CODE.fullmatch(pair_code):
                raise StoreInteractionError("bad_interaction")
        public = await self._status(base, declared, entries)
        raw = await self._call("POST", base, "session", body={"pair_code": pair_code} if pair_code else {})
        token = raw.get("token")
        if not isinstance(token, str) or not _TOKEN.fullmatch(token):
            raise StoreInteractionError("fetch", 502)
        record = {"base": base, "catalog_url": url, "privacy_url": privacy, "token": token,
                  "favorites_enabled": False}
        async with self.lock:
            self._require_unchanged_url(store_id, url)
            records = self._records()
            if store_id in records:
                raise StoreInteractionError("disconnect_required", 409)
            records[store_id] = record
            self._save(records)
        try:
            return await self._status(base, declared, entries, record)
        except StoreInteractionError as exc:
            if exc.reason == "unauthorized":
                async with self.lock:
                    self._remove_if_token(store_id, token)
                raise
            return {**public, "connected": True, "personal_unavailable": True}

    def _require_unchanged_url(self, store_id: str, url: str) -> None:
        try:
            current_url = self.lookup(store_id)
        except StoreError as exc:
            raise StoreInteractionError(exc.reason, 409) from exc
        if current_url != url:
            raise StoreInteractionError("changed", 409)

    def _remove_if_token(self, store_id: str, token: str) -> None:
        try:
            records = self._records()
        except StoreInteractionError:
            self._quarantine_corrupt_credentials()
            return
        existing = records.get(store_id)
        if isinstance(existing, dict) and existing.get("token") == token:
            del records[store_id]
            self._save(records)

    async def _detach(self, action, store_id, url, body, record):
        if record is None:
            raise StoreInteractionError("unauthorized", 409)
        delete = action == "interaction-delete"
        if delete and body.get("confirmed") is not True:
            raise StoreInteractionError("bad_interaction")
        await self._call("DELETE", record["base"], "identity" if delete else "session", token=record["token"])
        async with self.lock:
            self._remove_if_token(store_id, record["token"])
        return {"connected": False}

    async def run(self, action, store_id, body):
        if not isinstance(store_id, str) or not store_id:
            raise StoreInteractionError("changed", 400)
        # Local-only actions acquire only the short JSON lock and never block on remote HTTP.
        if action == "interaction-disconnect" and body.get("forget") is True:
            async with self.lock:
                self.lookup(store_id)
                self.prepare_remove(store_id, forget=True)
            return {"connected": False}
        if action == "interaction-favorites" and body.get("enabled") is False:
            async with self.lock:
                url = self.lookup(store_id)
                records = self._records()
                record = records.get(store_id)
                if record is not None:
                    if not self._valid_record(record, url):
                        raise StoreInteractionError("credentials", 500)
                    record["favorites_enabled"] = False
                    self._save(records)
                    return {"favorites_enabled": False, "favorites": None}
        async with self.lock:
            self.lookup(store_id)
        async with self._store_lock(store_id):
            async with self.lock:
                url = self.lookup(store_id)
                records = self._records()
                raw_record = records.get(store_id)
                if raw_record is not None and not self._valid_record(raw_record, url):
                    raise StoreInteractionError("credentials", 500)
                record = dict(raw_record) if raw_record is not None else None
            try:
                return await self._run(action, store_id, url, body, record)
            except StoreInteractionError as exc:
                if exc.reason != "unauthorized" or record is None:
                    raise
                async with self.lock:
                    self._remove_if_token(store_id, record["token"])
                if action != "interaction-status":
                    raise
                return await self._run(action, store_id, url, body, None)

    @staticmethod
    def _valid_record(record, url):
        if not isinstance(record, dict) or record.get("catalog_url") != url:
            return False
        base, token = record.get("base"), record.get("token")
        root = urljoin(url, "./")
        return (isinstance(base, str) and base.startswith(root)
                and re.fullmatch(r"(?:[A-Za-z0-9_-]+/)+", base[len(root):])
                and isinstance(token, str) and _TOKEN.fullmatch(token))

    async def _run(self, action, store_id, url, body, record):
        if action in ("interaction-disconnect", "interaction-delete"):
            return await self._detach(action, store_id, url, body, record)
        if action == "interaction-favorites" and body.get("enabled") is False and record is not None:
            async with self.lock:
                self._require_unchanged_url(store_id, url)
                records = self._records()
                existing = records.get(store_id)
                if isinstance(existing, dict) and existing.get("token") == record["token"]:
                    existing["favorites_enabled"] = False
                    self._save(records)
            return {"favorites_enabled": False, "favorites": None}
        catalog = await self.catalog(url)
        declaration = catalog.get("interactions")
        if declaration is None:
            raise StoreInteractionError("interaction_unavailable")
        base = urljoin(url, declaration["base_path"])
        privacy = urljoin(url, declaration["privacy_path"])
        declared = declaration["features"]
        if record is not None and (record["base"] != base or record["privacy_url"] != privacy):
            raise StoreInteractionError("interaction_changed", 409)
        entries = {entry["id"] for entry in catalog["entries"] if entry["status"] == "active"}

        if action == "interaction-connect" and record is None:
            return await self._connect(base, privacy, declared, entries, body, store_id, url)
        if action in ("interaction-status", "interaction-connect"):
            if action == "interaction-connect" and body.get("pair_code"):
                raise StoreInteractionError("disconnect_required", 409)
            return await self._status(base, declared, entries, record)
        if record is None:
            raise StoreInteractionError("unauthorized", 409)
        _, features = await self._negotiate(base, declared, record["token"])
        required = _WRITE_FEATURES.get(action)
        if required is not None and required not in features:
            raise StoreInteractionError("interaction_unavailable")
        return await self._write(action, store_id, url, base, body, entries, features, record)

    async def _write(self, action, store_id, url, base, body, entries, features, record):
        token = record["token"]
        if action == "interaction-pair":
            raw = await self._call("POST", base, "pair", token=token)
            code, expires = raw.get("pair_code"), raw.get("expires_in")
            if not isinstance(code, str) or not _PAIR_CODE.fullmatch(code) or not _integer(expires) or not 1 <= expires <= 600:
                raise StoreInteractionError("fetch", 502)
            return {"pair_code": _pair_prefix(base) + code, "expires_in": expires}

        if action == "interaction-favorites":
            enabled = body.get("enabled")
            if type(enabled) is not bool:
                raise StoreInteractionError("bad_interaction")
            favorites = await self._favorites(base, token)
            async with self.lock:
                self._require_unchanged_url(store_id, url)
                records = self._records()
                existing = records.get(store_id)
                if not isinstance(existing, dict) or existing.get("token") != token:
                    raise StoreInteractionError("unauthorized", 409)
                existing["favorites_enabled"] = True
                self._save(records)
            return {"favorites_enabled": True, "favorites": favorites}

        package = body.get("id")
        if not _package(package):
            raise StoreInteractionError("bad_interaction")
        if action == "interaction-favorite":
            target, revision = body.get("favorite"), body.get("revision")
            if (not record.get("favorites_enabled")
                    or type(target) is not bool or not _integer(revision) or (target and package not in entries)):
                raise StoreInteractionError("bad_interaction")
            raw = await self._call("PUT", base, f"favorites/{package}", token=token,
                                   body={"favorite": target, "revision": revision})
            return {"favorites": _snapshot(raw.get("favorites"))}

        if package not in entries:
            raise StoreInteractionError("package_missing")
        if action == "interaction-like" and type(body.get("liked")) is bool:
            route, payload = "like", {"liked": body["liked"]}
        elif (action == "interaction-rating" and "stars" in body
              and (body["stars"] is None or (type(body["stars"]) is int and 1 <= body["stars"] <= 5))):
            route, payload = "rating", {"stars": body["stars"]}
        else:
            raise StoreInteractionError("bad_interaction")
        raw = await self._call("PUT", base, f"packages/{package}/{route}", token=token, body=payload)
        return {"id": package, "personal": _personal(raw.get("personal")), "stats": _stats(raw.get("stats"), features)}
