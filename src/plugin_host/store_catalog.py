"""Version 1 static content stores. Remote fields never confer trust or permissions."""
from __future__ import annotations

import hashlib
import json
import re
from dataclasses import dataclass
from pathlib import Path
from urllib.parse import urlsplit

from src.localization.messages import t
from src.net.mirrors import validate_public_http_url
from src.version import needs_core_update
from .contributions import declared_trust_tier, explicit_contribution_permissions
from .manifest_validation import sensitive, valid_plugin_id
from .policy import effective_plugin_permissions
from .requirements import plugin_version_satisfies
from .store_covers import COVER_KINDS, cover_digest

MAX_STORE_BYTES = 2 * 1024 * 1024
STORE_PREFIX = "content-store:"
STORE_FEATURES = ("likes", "ratings", "favorites")
_PERMISSIONS = {"content.read", "content.import", "map.assets", "plugin.config"}
_ALLOWED_FILES = {".json", ".webp", ".png", ".jpg", ".jpeg", ".gif", ".md", ".txt", ".yaml", ".yml"}


class StoreError(ValueError):
    """A localized store policy rejection safe to expose to the owner."""

    def __init__(self, reason: str):
        self.reason = reason
        super().__init__(t(f"plugin_host.store_catalog.{reason}"))


def invalid(reason="invalid"):
    return StoreError(reason)


def validate_store_url(url: str) -> str:
    if not isinstance(url, str) or len(url) > 2048 or not url.isascii():
        raise invalid()
    parts = urlsplit(validate_public_http_url(url, resolve=False))
    hostname = (parts.hostname or "").lower()
    path = parts.path
    if (parts.scheme != "https" or parts.port not in (443, None)
            or not re.fullmatch(r"[a-z0-9.-]+\.[a-z][a-z0-9-]*", hostname)
            or ".." in hostname or hostname.startswith(".") or hostname.endswith(".")
            or "@" in parts.netloc
            or any(c in url for c in "?#\\%")
            or any(ord(c) <= 32 or ord(c) >= 127 for c in url)
            or not path.startswith("/") or "//" in path or not path.endswith(".json")
            or any(seg in (".", "..") for seg in path.split("/"))):
        raise invalid()
    return f"https://{hostname}{path}"


def _label(value, limit=128):
    if not isinstance(value, str) or len(value) > limit or not value.strip():
        raise invalid()
    value.encode("utf-8")
    if re.search(r"[\x00-\x08\x0b\x0c\x0e-\x1f\u202a-\u202e\u2066-\u2069]", value):
        raise invalid()
    return value.strip()


def _stats(raw):
    if not isinstance(raw, dict):
        return {}
    values = {k: raw[k] for k in ("downloads_total", "likes", "rating_count")
              if type(raw.get(k)) is int and 0 <= raw[k] <= 2**53 - 1}
    avg = raw.get("rating_average")
    if values.get("rating_count") and type(avg) in (int, float) and 1 <= avg <= 5:
        values["rating_average"] = avg
    return values


def _interactions(raw):
    """Unknown or unsafe declarations leave the static catalog usable."""
    if (not isinstance(raw, dict) or type(raw.get("protocol")) is not int
            or raw["protocol"] != 1):
        return None
    base = raw.get("base_path")
    privacy = raw.get("privacy_path")
    offered = raw.get("features")
    segment = r"[A-Za-z0-9_-]+"
    if (not isinstance(base, str) or len(base) > 256
            or not re.fullmatch(rf"(?:{segment}/)+", base)
            or not isinstance(privacy, str) or len(privacy) > 256
            or not re.fullmatch(rf"(?:{segment}/)*{segment}(?:\.[A-Za-z0-9_-]+)?", privacy)
            or not isinstance(offered, list)):
        return None
    features = [feature for feature in STORE_FEATURES if feature in offered]
    if not features:
        return None
    return {"protocol": 1, "base_path": base, "privacy_path": privacy, "features": features}


def parse_store(payload: bytes) -> dict:
    if len(payload) > MAX_STORE_BYTES:
        raise invalid()
    data = json.loads(payload.decode("utf-8"))
    if not isinstance(data, dict) or type(data.get("schema_version")) is not int or data["schema_version"] != 1:
        raise invalid()
    entries = data.get("entries")
    if not isinstance(entries, list) or len(entries) > 2000:
        raise invalid()
    rows = {}
    for entry in entries:
        if not isinstance(entry, dict) or not isinstance(entry.get("artifact"), dict):
            raise invalid()
        package_id = _label(entry.get("id"))
        version = _label(entry.get("version"), 48)
        status = entry.get("status")
        path = _label(entry["artifact"].get("path"), 512)
        digest = _label(entry["artifact"].get("sha256"))
        if (not valid_plugin_id(package_id) or package_id in rows
                or not re.fullmatch(r"[0-9]+(?:\.[0-9]+){0,3}", version)
                or status not in ("active", "paused", "withdrawn")
                or not re.fullmatch(r"(?:[A-Za-z0-9_-]+/)*[A-Za-z0-9_-][A-Za-z0-9._-]*\.dfplugin", path)
                or not re.fullmatch(r"[0-9a-f]{64}", digest)):
            raise invalid()
        rows[package_id] = {
            "id": package_id, "name": _label(entry.get("name")), "version": version,
            "description": _label(entry["description"], 2048) if entry.get("description") else "",
            "status": status, "artifact": {"path": path, "sha256": digest},
            "stats": _stats(entry.get("stats")),
        }
        cover = entry.get("cover_sha256")
        if status == "active" and cover_digest(cover):
            rows[package_id]["cover_sha256"] = cover
        kind = entry.get("cover_kind")
        if isinstance(kind, str) and kind in COVER_KINDS:
            rows[package_id]["cover_kind"] = kind
    result = {"name": _label(data.get("name")), "entries": list(rows.values()),
              "digest": hashlib.sha256(payload).hexdigest()}
    if interactions := _interactions(data.get("interactions")):
        result["interactions"] = interactions
    return result


@dataclass(frozen=True)
class StoreSelection:
    store_id: str
    package_id: str
    version: str
    sha256: str
    expected_state: str = ""

    @property
    def source(self):
        return STORE_PREFIX + self.store_id

    def state(self, runtime, receipt) -> str:
        if runtime is None:
            return "install"
        if (runtime.source == "builtin" or receipt.get("source") != self.source
                or receipt.get("version") != runtime.manifest.get("version") or runtime.status == "failed"):
            return "conflict"
        old = receipt["version"]
        if self.version == old and self.sha256 == receipt.get("artifact_hash"):
            return "installed"
        if plugin_version_satisfies(old, self.version) and not plugin_version_satisfies(self.version, old):
            return "update"
        return "conflict"


def validate_static_pack(manifest: dict, schema: dict, directory: Path) -> None:
    """Restrict remote installs further than the local import contract."""
    properties = schema.get("properties", {})
    enabled = properties.get("enabled", {})
    permissions = set(effective_plugin_permissions(manifest, schema)) | set(explicit_contribution_permissions(manifest))
    if (manifest.get("plugin_type") != "content-pack"
            or manifest.get("content_delivery_mode") != "catalog"
            or manifest.get("entrypoint") is not None or manifest.get("prebuilt_ui")
            or declared_trust_tier(manifest) != "static"
            or not permissions <= _PERMISSIONS
            or set(properties) - {"enabled"} or sensitive(enabled) or enabled.get("default", False) is not False
            or ("enabled" in properties and enabled.get("type") != "boolean")
            or needs_core_update(str(manifest.get("min_app_version") or ""))
            or any(p.is_file() and p.suffix.lower() not in _ALLOWED_FILES and p.name != "LICENSE"
                   for p in directory.rglob("*"))):
        raise invalid("unsupported")
