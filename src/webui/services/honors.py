# -*- coding: utf-8 -*-
"""Honors / commemorative badge verification, local persistence, and wall proxy.

This module is strictly decoupled from gameplay mechanics and GameInstance
persistence. Credentials are verified offline with an Ed25519 public key and
stored in ``<host_data_dir>/honors.json``.
"""

from __future__ import annotations

import base64
import json
import logging
import os
import re
import time
from dataclasses import dataclass
from pathlib import Path
from typing import Any

import aiohttp
from cryptography.exceptions import InvalidSignature
from cryptography.hazmat.primitives.asymmetric.ed25519 import (
    Ed25519PrivateKey,
    Ed25519PublicKey,
)

from src.localization import messages
from src.localization.messages import REQUIRED_LOCALES, t

logger = logging.getLogger("trpg")

TOKEN_PREFIX = "DFB1"
_BADGE_ID_RE = re.compile(r"^[a-z0-9][a-z0-9_-]{0,47}$")
_HOLDER_ID_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9_-]{1,39}$")
_MAX_BADGES_PER_TOKEN = 64
_MAX_NAME_LENGTH = 64
_MAX_CAMPAIGN_KEY_LENGTH = 64
_MAX_CAMPAIGN_TITLE_LENGTH = 120
_MAX_CAMPAIGN_SUMMARY_LENGTH = 300
_MAX_CAMPAIGN_BADGES = 16
_WALL_CACHE_TTL_SECONDS = 300.0
# Same-key minimum spacing between outbound wall fetches, so ``refresh=1`` (or
# repeated q= searches) cannot be used to spam requests from this host.
_WALL_FETCH_MIN_SECONDS = 5.0
# Cap on the remote wall response body accepted for parsing.
_MAX_WALL_BODY_BYTES = 2 * 1024 * 1024
# How much of the wall body to pull per read. ``StreamReader.read(n)`` returns as
# soon as *some* bytes are available, so a single bounded read truncates any
# body that arrives in more than one network segment; the body is iterated.
_WALL_READ_CHUNK_BYTES = 64 * 1024
_REMOTE_TIMEOUT_SECONDS = 5.0

# Public Ed25519 key (32-byte raw key encoded as base64url without padding).
# Can be overridden via DICEFRAME_HONORS_PUBLIC_KEY for testing or custom deployments.
DEFAULT_HONORS_PUBLIC_KEY = "FmA0z2-et40rt-zlQtCTAXdV9I0rzTX33feCLNREfvk"
DEFAULT_REDEEM_URL = "https://diceframe.com/redeem"
DEFAULT_HONORS_API_BASE = "https://diceframe.com/badge"


class HonorsTokenError(ValueError):
    """Raised when an honors credential token fails structural or signature checks.

    ``code`` is the stable snake_case reason; it doubles as the key of the
    user-facing text in ``locales/webui/services/honors.*.yml``.
    """

    def __init__(self, code: str) -> None:
        super().__init__(code)
        self.code = code


def _b64url_encode(raw: bytes) -> str:
    return base64.urlsafe_b64encode(raw).rstrip(b"=").decode("ascii")


def _b64url_decode(text: str) -> bytes:
    cleaned = text.strip()
    if not cleaned:
        raise ValueError("empty base64url segment")
    padding = "=" * (-len(cleaned) % 4)
    return base64.urlsafe_b64decode(cleaned + padding)


def load_ed25519_public_key(encoded: str) -> Ed25519PublicKey:
    """Decode a 32-byte raw base64url Ed25519 public key."""
    try:
        raw = _b64url_decode(encoded)
    except Exception as exc:
        raise ValueError("invalid honors public key encoding") from exc
    if len(raw) != 32:
        raise ValueError("honors public key must be 32 raw bytes")
    return Ed25519PublicKey.from_public_bytes(raw)


def sign_honors_token(
    payload: dict[str, Any],
    private_key: Ed25519PrivateKey | bytes,
) -> str:
    """Sign a canonical DFB1 honors credential token (for issuers and tests)."""
    key = (
        private_key
        if isinstance(private_key, Ed25519PrivateKey)
        else Ed25519PrivateKey.from_private_bytes(private_key)
    )
    normalized = _validate_payload_dict(payload)
    payload_bytes = json.dumps(
        normalized,
        ensure_ascii=False,
        separators=(",", ":"),
        sort_keys=True,
    ).encode("utf-8")
    payload_segment = _b64url_encode(payload_bytes)
    signing_input = f"{TOKEN_PREFIX}.{payload_segment}".encode("ascii")
    signature = key.sign(signing_input)
    return f"{TOKEN_PREFIX}.{payload_segment}.{_b64url_encode(signature)}"


def _validate_payload_dict(raw: Any) -> dict[str, Any]:
    if not isinstance(raw, dict):
        raise HonorsTokenError("invalid_payload")

    holder_id = str(raw.get("id") or "").strip()
    if not _HOLDER_ID_RE.match(holder_id):
        raise HonorsTokenError("invalid_holder_id")

    name = str(raw.get("name") or "").strip()
    if not name or len(name) > _MAX_NAME_LENGTH:
        raise HonorsTokenError("invalid_name")

    raw_badges = raw.get("badges")
    if not isinstance(raw_badges, list) or not raw_badges:
        raise HonorsTokenError("invalid_badges")

    badges: list[str] = []
    seen: set[str] = set()
    for item in raw_badges:
        if not isinstance(item, str):
            raise HonorsTokenError("invalid_badges")
        bid = item.strip()
        if not _BADGE_ID_RE.match(bid):
            raise HonorsTokenError("invalid_badges")
        if bid not in seen:
            seen.add(bid)
            badges.append(bid)
        if len(badges) > _MAX_BADGES_PER_TOKEN:
            raise HonorsTokenError("invalid_badges")

    iat_raw = raw.get("iat")
    if not isinstance(iat_raw, int) or isinstance(iat_raw, bool) or iat_raw <= 0:
        raise HonorsTokenError("invalid_iat")

    normalized: dict[str, Any] = {
        "id": holder_id,
        "name": name,
        "badges": badges,
        "iat": iat_raw,
    }
    raw_ed = raw.get("ed")
    if isinstance(raw_ed, dict):
        editions: dict[str, int] = {}
        for k, v in raw_ed.items():
            if (
                isinstance(k, str)
                and _BADGE_ID_RE.match(k.strip())
                and isinstance(v, int)
                and not isinstance(v, bool)
                and v > 0
            ):
                editions[k.strip()] = v
        if editions:
            normalized["ed"] = dict(sorted(editions.items()))
    note = raw.get("note")
    if isinstance(note, str) and note.strip():
        normalized["note"] = note.strip()[:120]
    return normalized


def verify_honors_token(
    token: str,
    public_key: Ed25519PublicKey,
) -> dict[str, Any]:
    """Verify a DFB1 offline honors token and return its validated payload."""
    if not isinstance(token, str):
        raise HonorsTokenError("invalid_format")
    cleaned = token.strip()
    parts = cleaned.split(".")
    if len(parts) != 3 or parts[0] != TOKEN_PREFIX:
        raise HonorsTokenError("invalid_format")

    _, payload_segment, sig_segment = parts
    try:
        payload_bytes = _b64url_decode(payload_segment)
        sig_bytes = _b64url_decode(sig_segment)
    except Exception as exc:
        raise HonorsTokenError("invalid_encoding") from exc

    if len(sig_bytes) != 64:
        raise HonorsTokenError("invalid_signature")

    signing_input = f"{TOKEN_PREFIX}.{payload_segment}".encode("ascii")
    try:
        public_key.verify(sig_bytes, signing_input)
    except InvalidSignature as exc:
        raise HonorsTokenError("invalid_signature") from exc

    try:
        decoded = json.loads(payload_bytes.decode("utf-8"))
    except Exception as exc:
        raise HonorsTokenError("invalid_payload") from exc

    return _validate_payload_dict(decoded)


#: Translated badge fields; each reads the ``badge_<id>_<field>`` key of the honors catalog.
_BADGE_TEXT_FIELDS = ("craft", "name", "subtitle", "description", "obtain_hint")
_CATALOG_MESSAGES = "webui.services.honors"


def _badge_text(badge_id: str, field: str) -> dict[str, str]:
    """One badge field in every catalog language; empty when no text is declared."""
    key = f"{_CATALOG_MESSAGES}.badge_{badge_id.replace('-', '_')}_{field}"
    text: dict[str, str] = {}
    for language in REQUIRED_LOCALES:
        if messages.has(key, language):
            text[language] = t(key, language)
    return text


def _builtin_badge(badge_id: str, **shape: Any) -> dict[str, Any]:
    """Identity and shape from code, display text from the catalog."""
    entry: dict[str, Any] = {"id": badge_id, **shape}
    for field in _BADGE_TEXT_FIELDS:
        text = _badge_text(badge_id, field)
        if text:
            entry[field] = text
    return entry


def builtin_badge_catalog() -> list[dict[str, Any]]:
    """Offline fallback catalog of commemorative DiceFrame honors.

    Display text lives in ``locales/webui/services/honors.*.yml`` so the catalog
    follows the client language without translated literals in this module.
    """
    return [
        _builtin_badge(
            "pioneer",
            category="milestone",
            shape="shield",
            wall_mode="listed",
            theme="starlight",
        ),
        _builtin_badge(
            "world_weaver",
            category="creation",
            shape="coin",
            wall_mode="listed",
            theme="celestial",
        ),
        _builtin_badge(
            "chronicler",
            category="creation",
            shape="wax-seal",
            wall_mode="listed",
            theme="crimson",
        ),
        _builtin_badge(
            "arcane_forger",
            category="community",
            shape="hexagon",
            wall_mode="listed",
            theme="jade",
        ),
        _builtin_badge(
            "bug_hunter",
            category="community",
            shape="hexagon",
            wall_mode="listed",
            theme="verdigris",
        ),
        _builtin_badge(
            "stargazer",
            category="community",
            shape="star",
            wall_mode="counter",
            theme="solaris",
        ),
        _builtin_badge(
            "voyage_mark",
            category="milestone",
            shape="compass",
            wall_mode="counter",
            theme="bronze",
        ),
        # Locked badges flagged ``hide_when_locked`` stay out of the client's personal
        # showcase; the community wall and the website catalog still list them.
        _builtin_badge(
            "core_dev",
            category="tribute",
            shape="octagon",
            wall_mode="listed",
            theme="amethyst",
            hide_when_locked=True,
        ),
        _builtin_badge(
            "lantern_keeper",
            category="tribute",
            shape="diamond",
            wall_mode="listed",
            theme="lantern",
        ),
    ]


@dataclass
class _CachedWall:
    fetched_at: float
    payload: dict[str, Any]


class HonorsService:
    """Owns offline credential verification, local persistence, and optional wall fetches."""

    def __init__(
        self,
        data_dir: Path | str,
        *,
        public_key_b64: str | None = None,
        api_base: str | None = None,
        redeem_url: str | None = None,
    ) -> None:
        self._data_dir = Path(data_dir)
        self._store_path = self._data_dir / "honors.json"
        key_text = (
            public_key_b64
            if public_key_b64 is not None
            else os.environ.get("DICEFRAME_HONORS_PUBLIC_KEY", "").strip()
            or DEFAULT_HONORS_PUBLIC_KEY
        )
        self._public_key = load_ed25519_public_key(key_text)
        base_text = (
            api_base
            if api_base is not None
            else os.environ.get("DICEFRAME_HONORS_API_BASE", DEFAULT_HONORS_API_BASE)
        )
        self._api_base = base_text.strip().rstrip("/")
        redeem_text = (
            redeem_url
            if redeem_url is not None
            else os.environ.get("DICEFRAME_HONORS_REDEEM_URL", DEFAULT_REDEEM_URL)
        )
        self._redeem_url = redeem_text.strip() or DEFAULT_REDEEM_URL
        self._wall_cache: dict[str, _CachedWall] = {}
        self._wall_fetch_times: dict[str, float] = {}

    def _read_raw_store(self) -> dict[str, Any]:
        if not self._store_path.exists():
            return {}
        try:
            data = json.loads(self._store_path.read_text(encoding="utf-8"))
            return data if isinstance(data, dict) else {}
        except Exception:
            logger.warning("Honors store is unreadable; treating as empty.")
            return {}

    def _write_raw_store(self, data: dict[str, Any]) -> None:
        self._data_dir.mkdir(parents=True, exist_ok=True)
        tmp = self._store_path.with_suffix(".json.tmp")
        tmp.write_text(
            json.dumps(data, ensure_ascii=False, indent=2) + "\n",
            encoding="utf-8",
        )
        os.replace(tmp, self._store_path)

    def _active_credential(self) -> tuple[dict[str, Any] | None, str | None]:
        stored = self._read_raw_store()
        token = stored.get("token")
        if not isinstance(token, str) or not token.strip():
            return None, None
        try:
            payload = verify_honors_token(token, self._public_key)
        except HonorsTokenError as exc:
            logger.warning("Stored honors credential failed verification: %s", exc.code)
            return None, exc.code

        featured = str(stored.get("featured_badge_id") or "").strip()
        if featured not in payload["badges"]:
            featured = payload["badges"][0]
        activated_at = stored.get("activated_at")
        return {
            "id": payload["id"],
            "name": payload["name"],
            "badges": payload["badges"],
            "iat": payload["iat"],
            "token": token.strip(),
            "owner_uid": str(stored.get("owner_uid") or "").strip(),
            **({"editions": payload["ed"]} if "ed" in payload else {}),
            **({"note": payload["note"]} if "note" in payload else {}),
            "featured_badge_id": featured,
            "activated_at": activated_at if isinstance(activated_at, int) else payload["iat"],
        }, None

    def get_state(self) -> dict[str, Any]:
        active, warning = self._active_credential()
        result: dict[str, Any] = {
            "ok": True,
            "catalog": builtin_badge_catalog(),
            "active": active,
            "remote_configured": bool(self._api_base),
            "redeem_url": self._redeem_url,
        }
        if warning:
            result["warning"] = warning
        return result

    def get_display_state(self) -> dict[str, Any]:
        """Token-free projection for non-owner clients (seated multiplayer players).

        Same envelope as ``get_state``, but ``active`` carries only the display
        fields, so remote clients can render the badge pin without ever holding
        the credential token. ``owner_uid`` tells them whose plaque it is.
        """
        active, warning = self._active_credential()
        projected: dict[str, Any] | None = None
        if active:
            projected = {
                "id": active["id"],
                "name": active["name"],
                "badges": active["badges"],
                **({"editions": active["editions"]} if "editions" in active else {}),
                "featured_badge_id": active["featured_badge_id"],
                "owner_uid": active["owner_uid"],
            }
        result: dict[str, Any] = {
            "ok": True,
            "catalog": builtin_badge_catalog(),
            "active": projected,
            "remote_configured": bool(self._api_base),
            "redeem_url": self._redeem_url,
        }
        if warning:
            result["warning"] = warning
        return result

    def ensure_owner_uid(self, owner_uid: str) -> None:
        """Legacy backfill: record the owner identity on the first owner visit."""
        cleaned = str(owner_uid or "").strip()
        if not cleaned:
            return
        stored = self._read_raw_store()
        if not isinstance(stored.get("token"), str) or stored.get("owner_uid"):
            return
        stored["owner_uid"] = cleaned
        self._write_raw_store(stored)

    def activate_token(self, token: str, *, owner_uid: str = "") -> dict[str, Any]:
        payload = verify_honors_token(token, self._public_key)
        existing = self._read_raw_store()
        previous_featured = str(existing.get("featured_badge_id") or "").strip()
        featured = (
            previous_featured
            if previous_featured in payload["badges"]
            else payload["badges"][0]
        )
        self._write_raw_store(
            {
                "version": 1,
                "token": token.strip(),
                # The activating device owns this installation's plaque; other
                # clients only ever see the token-free display projection.
                "owner_uid": str(owner_uid or "").strip(),
                "featured_badge_id": featured,
                "activated_at": int(time.time()),
            }
        )
        return self.get_state()

    def set_featured_badge(self, badge_id: str) -> dict[str, Any]:
        active, _ = self._active_credential()
        if active is None:
            raise HonorsTokenError("not_activated")
        cleaned = str(badge_id or "").strip()
        if cleaned and cleaned not in active["badges"]:
            raise HonorsTokenError("badge_not_owned")
        stored = self._read_raw_store()
        stored["featured_badge_id"] = cleaned or active["badges"][0]
        self._write_raw_store(stored)
        return self.get_state()

    def clear_credential(self) -> dict[str, Any]:
        try:
            self._store_path.unlink(missing_ok=True)
        except OSError:
            logger.warning("Failed to remove honors.json during clear.")
        return self.get_state()

    def _offline_wall_response(
        self,
        *,
        page: int,
        limit: int,
        badge: str,
        query: str,
        reason: str,
    ) -> dict[str, Any]:
        active, _ = self._active_credential()
        items: list[dict[str, Any]] = []
        counters: dict[str, int] = {}
        catalog = builtin_badge_catalog()
        mode_by_id = {entry["id"]: entry.get("wall_mode", "listed") for entry in catalog}

        if active:
            listed_badges = [b for b in active["badges"] if mode_by_id.get(b, "listed") == "listed"]
            for bid in active["badges"]:
                if mode_by_id.get(bid) == "counter":
                    counters[bid] = counters.get(bid, 0) + 1
            if listed_badges:
                matches_badge = not badge or badge in listed_badges
                q = query.lower()
                matches_query = (
                    not q
                    or q in active["name"].lower()
                    or q in active["id"].lower()
                )
                if matches_badge and matches_query:
                    items.append(
                        {
                            "id": active["id"],
                            "name": active["name"],
                            "badges": listed_badges,
                            "featured_badge_id": active["featured_badge_id"],
                            "is_self": True,
                        }
                    )

        return {
            "ok": True,
            "source": "offline",
            "reason": reason,
            "page": page,
            "limit": limit,
            "total": len(items),
            "items": items,
            "counters": counters,
            "catalog": catalog,
            "revoked": [],
            "campaigns": [],
        }

    async def fetch_wall(
        self,
        *,
        page: int = 1,
        limit: int = 60,
        badge: str = "",
        query: str = "",
        refresh: bool = False,
    ) -> dict[str, Any]:
        safe_page = max(1, min(page, 500))
        safe_limit = max(1, min(limit, 100))
        safe_badge = badge.strip()[:48]
        safe_query = query.strip()[:64]

        if not self._api_base:
            return self._offline_wall_response(
                page=safe_page,
                limit=safe_limit,
                badge=safe_badge,
                query=safe_query,
                reason="remote_not_configured",
            )

        cache_key = f"{safe_page}:{safe_limit}:{safe_badge}:{safe_query}"
        now = time.monotonic()
        cached = self._wall_cache.get(cache_key)
        if cached and not refresh and (now - cached.fetched_at) < _WALL_CACHE_TTL_SECONDS:
            return cached.payload
        # A searched wall turns every call into an outbound request from this
        # host; keep one small same-key throttle in front of the remote fetch.
        if (
            safe_query
            and (now - self._wall_fetch_times.get(cache_key, 0.0)) < _WALL_FETCH_MIN_SECONDS
        ):
            if cached:
                return cached.payload
            return self._offline_wall_response(
                page=safe_page,
                limit=safe_limit,
                badge=safe_badge,
                query=safe_query,
                reason="search_throttled",
            )
        self._wall_fetch_times[cache_key] = now

        params: dict[str, str] = {
            "page": str(safe_page),
            "limit": str(safe_limit),
        }
        if safe_badge:
            params["badge"] = safe_badge
        if safe_query:
            params["q"] = safe_query

        url = f"{self._api_base}/api/honors"
        try:
            timeout = aiohttp.ClientTimeout(total=_REMOTE_TIMEOUT_SECONDS)
            async with aiohttp.ClientSession(timeout=timeout) as session:
                async with session.get(url, params=params) as response:
                    if response.status != 200:
                        raise RuntimeError(f"honors wall HTTP {response.status}")
                    body = bytearray()
                    async for chunk in response.content.iter_chunked(_WALL_READ_CHUNK_BYTES):
                        body += chunk
                        if len(body) > _MAX_WALL_BODY_BYTES:
                            raise RuntimeError("honors wall payload exceeds size limit")
                    raw = json.loads(bytes(body).decode("utf-8"))
        except Exception as exc:
            logger.info("Honors wall remote fetch unavailable (%s); falling back offline.", exc)
            return self._offline_wall_response(
                page=safe_page,
                limit=safe_limit,
                badge=safe_badge,
                query=safe_query,
                reason="remote_unavailable",
            )

        if not isinstance(raw, dict):
            return self._offline_wall_response(
                page=safe_page,
                limit=safe_limit,
                badge=safe_badge,
                query=safe_query,
                reason="remote_invalid",
            )

        merged_catalog = _merge_catalog(builtin_badge_catalog(), raw.get("catalog"))
        revoked = [str(item) for item in raw.get("revoked", []) if isinstance(item, str)]
        result: dict[str, Any] = {
            "ok": True,
            "source": "remote",
            "page": int(raw.get("page") or safe_page),
            "limit": int(raw.get("limit") or safe_limit),
            "total": int(raw.get("total") or 0),
            "items": raw.get("items") if isinstance(raw.get("items"), list) else [],
            "counters": raw.get("counters") if isinstance(raw.get("counters"), dict) else {},
            "catalog": merged_catalog,
            "revoked": revoked,
            "campaigns": _sanitize_campaigns(raw.get("campaigns")),
        }
        self._wall_cache[cache_key] = _CachedWall(fetched_at=now, payload=result)
        return result


def _merge_catalog(
    builtin: list[dict[str, Any]],
    remote: Any,
) -> list[dict[str, Any]]:
    merged: dict[str, dict[str, Any]] = {entry["id"]: dict(entry) for entry in builtin}
    order: list[str] = [entry["id"] for entry in builtin]
    if isinstance(remote, list):
        for entry in remote:
            if not isinstance(entry, dict):
                continue
            bid = str(entry.get("id") or "").strip()
            if not _BADGE_ID_RE.match(bid):
                continue
            if bid not in merged:
                order.append(bid)
            merged[bid] = {**merged.get(bid, {}), **_sanitize_catalog_entry(entry), "id": bid}
    return [merged[bid] for bid in order]


def _sanitize_catalog_entry(entry: dict[str, Any]) -> dict[str, Any]:
    """A remote catalog entry with artwork URLs restricted to http(s).

    The remote payload is untrusted; text fields are escaped where they are
    rendered, but URL-shaped fields must already be URLs before they reach a
    ``v-html`` / ``url(...)`` sink in the client.
    """
    return {
        key: value
        for key, value in entry.items()
        if key not in ("image_url", "mask_url")
        or (isinstance(value, str) and value.startswith(("https://", "http://")))
    }


def _campaign_text(value: Any, limit: int) -> str:
    """A remote campaign string, or empty when the field is missing or not text."""
    return value.strip()[:limit] if isinstance(value, str) else ""


def _campaign_badge_ids(entry: dict[str, Any]) -> list[str]:
    """Valid badge ids from ``badge_ids``, or from the comma-joined ``badge_id``."""
    raw_ids = entry.get("badge_ids")
    raw_badge_id = entry.get("badge_id")
    if isinstance(raw_ids, list):
        candidates: list[Any] = raw_ids
    elif isinstance(raw_badge_id, str):
        candidates = raw_badge_id.split(",")
    else:
        candidates = []
    badge_ids: list[str] = []
    for item in candidates:
        if not isinstance(item, str):
            continue
        bid = item.strip()
        if _BADGE_ID_RE.match(bid) and bid not in badge_ids:
            badge_ids.append(bid)
            if len(badge_ids) >= _MAX_CAMPAIGN_BADGES:
                break
    return badge_ids


def _sanitize_campaigns(raw: Any) -> list[dict[str, Any]]:
    """Public campaigns of the remote wall payload, reduced to a known shape.

    The remote payload is untrusted: entries that are not objects, or that lack a
    slug, a code, or at least one valid badge id, are dropped, and every kept
    field is normalized so the client never has to re-validate it.
    """
    campaigns: list[dict[str, Any]] = []
    if not isinstance(raw, list):
        return campaigns
    for entry in raw:
        if not isinstance(entry, dict):
            continue
        slug = _campaign_text(entry.get("slug"), _MAX_CAMPAIGN_KEY_LENGTH)
        code = _campaign_text(entry.get("code"), _MAX_CAMPAIGN_KEY_LENGTH)
        is_claim = entry.get("claim") is True
        badge_ids = _campaign_badge_ids(entry)
        if not slug or (not code and not is_claim) or not badge_ids:
            continue
        expires_at = entry.get("expires_at")
        normalized_entry: dict[str, Any] = {
            "slug": slug,
            "badge_id": ",".join(badge_ids),
            "badge_ids": badge_ids,
            "code": code,
            "title_zh": _campaign_text(entry.get("title_zh"), _MAX_CAMPAIGN_TITLE_LENGTH),
            "title_en": _campaign_text(entry.get("title_en"), _MAX_CAMPAIGN_TITLE_LENGTH),
            "summary_zh": _campaign_text(entry.get("summary_zh"), _MAX_CAMPAIGN_SUMMARY_LENGTH),
            "summary_en": _campaign_text(entry.get("summary_en"), _MAX_CAMPAIGN_SUMMARY_LENGTH),
            "expires_at": expires_at if isinstance(expires_at, int) and not isinstance(expires_at, bool) else None,
        }
        if is_claim:
            normalized_entry["claim"] = True
        campaigns.append(normalized_entry)
    return campaigns
