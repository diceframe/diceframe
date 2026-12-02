"""Lightweight account-free Player Passport store for scoped character cards.

Players do not need passwords or user accounts.  A player may generate an
opaque high-entropy passport token (``dfp_<hex>``) and pass it in the
``X-Player-Passport`` header to access and edit ONLY cards scoped to their
own ``passport:<id>`` scope, while public/plugin cards remain read-only and
the owner's private cards stay completely hidden.
"""

from __future__ import annotations

import hashlib
import json
import secrets
import threading
import time
from pathlib import Path
from typing import Any


PASSPORT_HEADER = "X-Player-Passport"
PASSPORT_TOKEN_PREFIX = "dfp_"
PASSPORT_SCOPE_PREFIX = "passport:"
MAX_PASSPORTS = 5000


def hash_passport_token(token: str) -> str:
    return hashlib.sha256(token.encode("utf-8")).hexdigest()


def is_passport_scope(scope: Any) -> bool:
    text = str(scope or "").strip()
    return text.startswith(PASSPORT_SCOPE_PREFIX) and len(text) > len(PASSPORT_SCOPE_PREFIX)


class PlayerPassportStore:
    """Persist hashed player passport records under the data directory."""

    def __init__(self, path: Path) -> None:
        self.path = Path(path).resolve()
        self._lock = threading.RLock()
        self._cache: dict[str, dict[str, Any]] | None = None
        self._cache_mtime_ns: int = -1

    def _load(self) -> dict[str, dict[str, Any]]:
        try:
            stat = self.path.stat()
            if self._cache is not None and stat.st_mtime_ns == self._cache_mtime_ns:
                return dict(self._cache)
            raw = json.loads(self.path.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            self._cache = {}
            self._cache_mtime_ns = -1
            return {}
        if not isinstance(raw, dict):
            self._cache = {}
            self._cache_mtime_ns = stat.st_mtime_ns
            return {}
        items = raw.get("passports")
        parsed = items if isinstance(items, dict) else {}
        self._cache = dict(parsed)
        self._cache_mtime_ns = stat.st_mtime_ns
        return dict(parsed)

    def _save(self, items: dict[str, dict[str, Any]]) -> None:
        self.path.parent.mkdir(parents=True, exist_ok=True)
        tmp = self.path.with_suffix(".json.tmp")
        tmp.write_text(
            json.dumps({"schema": 1, "passports": items}, ensure_ascii=False, indent=2),
            encoding="utf-8",
        )
        tmp.replace(self.path)
        try:
            self._cache_mtime_ns = self.path.stat().st_mtime_ns
        except OSError:
            self._cache_mtime_ns = -1
        self._cache = dict(items)

    def issue(self, label: str = "") -> dict[str, Any]:
        token = PASSPORT_TOKEN_PREFIX + secrets.token_hex(24)
        token_hash = hash_passport_token(token)
        passport_id = secrets.token_hex(6)
        scope = f"{PASSPORT_SCOPE_PREFIX}{passport_id}"
        clean_label = str(label or "").strip()[:60]
        record = {
            "scope": scope,
            "passport_id": passport_id,
            "label": clean_label,
            "created_at": int(time.time()),
        }
        with self._lock:
            items = self._load()
            if len(items) >= MAX_PASSPORTS:
                # 淘汰最老的记录以保持有界存储，防止公网刷爆磁盘。
                oldest_key = min(
                    items,
                    key=lambda key: int((items.get(key) or {}).get("created_at") or 0),
                )
                items.pop(oldest_key, None)
            items[token_hash] = record
            self._save(items)
        return {
            "token": token,
            "scope": scope,
            "passport_id": passport_id,
            "label": clean_label,
        }

    def resolve(self, raw_token: str | None) -> dict[str, Any] | None:
        token = str(raw_token or "").strip()
        if not token or not token.startswith(PASSPORT_TOKEN_PREFIX) or len(token) < 20:
            return None
        digest = hash_passport_token(token)
        with self._lock:
            record = self._load().get(digest)
            return dict(record) if isinstance(record, dict) else None
