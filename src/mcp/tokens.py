"""Scoped personal access tokens dedicated exclusively to ``/api/mcp``.

Tokens are prefixed with ``dfmcp_`` and persisted only as SHA-256 digests.
Unlike paired device tokens, an MCP token never authenticates general WebUI
endpoints (``/api/config``, ``/api/plugins``, ``/api/mcp/tokens``, etc.) and
explicitly constrains allowed domains and action effects so external AI agents
can safely read and write within the exact boundary approved by the owner.
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
import hashlib
import json
import logging
import os
from pathlib import Path
import re
import secrets
import time
from typing import Any, Iterable

from src.application_actions import ApplicationAction

logger = logging.getLogger("trpg")

MCP_TOKEN_PREFIX = "dfmcp_"
MAX_MCP_TOKENS = 64
MAX_LABEL_CHARS = 64
LAST_SEEN_FLUSH_SECONDS = 60
_DOMAIN_RE = re.compile(r"^[a-z][a-z0-9_-]{0,39}$")

# Host-administration domains and arbitrary host execution actions are never
# exposed across the external MCP / CLI boundary, regardless of token flags.
FORBIDDEN_MCP_DOMAINS: frozenset[str] = frozenset({"settings", "plugins"})
FORBIDDEN_MCP_ACTIONS: frozenset[str] = frozenset({
    "creator_project_worker_run",
    "set_plugin_enabled",
    "invoke_plugin_tool",
    "diagnose_runtime",
    "read_settings",
    "patch_settings",
})


def _now_utc() -> datetime:
    return datetime.now(timezone.utc)


def _now_iso() -> str:
    return _now_utc().isoformat(timespec="seconds").replace("+00:00", "Z")


def _parse_iso(value: str) -> datetime | None:
    text = str(value or "").strip()
    if not text:
        return None
    try:
        if text.endswith("Z"):
            text = text[:-1] + "+00:00"
        parsed = datetime.fromisoformat(text)
        return parsed if parsed.tzinfo is not None else parsed.replace(tzinfo=timezone.utc)
    except ValueError:
        return None


def _digest(token: str) -> str:
    return hashlib.sha256(token.strip().encode("utf-8")).hexdigest()


def _sanitize_label(value: object) -> str:
    return " ".join(str(value or "").split())[:MAX_LABEL_CHARS]


def normalize_domains(domains: Iterable[object] | None) -> tuple[str, ...]:
    if not domains:
        return ()
    if isinstance(domains, (str, bytes, dict)):
        raise ValueError("domains must be a list of domain names")
    seen: list[str] = []
    for raw in domains:
        if not isinstance(raw, str):
            raise ValueError(f"invalid MCP domain: {raw!r}")
        item = raw.strip()
        if not item:
            continue
        if not _DOMAIN_RE.fullmatch(item):
            raise ValueError(f"invalid MCP domain: {item!r}")
        if item in FORBIDDEN_MCP_DOMAINS:
            raise ValueError(f"MCP domain is not permitted for external clients: {item!r}")
        if item not in seen:
            seen.append(item)
    return tuple(seen)


@dataclass(frozen=True)
class McpTokenGrant:
    """Verified capability boundary attached to one MCP request."""

    token_id: str
    label: str
    owner_id: str
    domains: tuple[str, ...] = ()
    allow_write: bool = False
    allow_disclosure: bool = False
    allow_external: bool = False
    allow_destructive: bool = False
    expires_at: str = ""
    is_scoped_token: bool = True

    def allows_domain(self, domain: str) -> bool:
        if domain in FORBIDDEN_MCP_DOMAINS:
            return False
        if not self.domains:
            return True
        return domain in self.domains

    def allows_effect(self, effect: str) -> bool:
        if effect == "read":
            return True
        if effect == "write":
            return self.allow_write
        if effect == "disclosure":
            return self.allow_disclosure
        if effect == "external":
            return self.allow_external
        if effect == "destructive":
            return self.allow_destructive
        return False

    def allows(self, action: ApplicationAction) -> bool:
        if action.uses_draft or getattr(action, "creates_draft", False):
            return False
        if action.name in FORBIDDEN_MCP_ACTIONS:
            return False
        if not self.allows_domain(action.domain):
            return False
        return self.allows_effect(action.effective_effect)

    def summary(self) -> dict[str, Any]:
        return {
            "token_id": self.token_id,
            "label": self.label,
            "owner_id": self.owner_id,
            "domains": list(self.domains),
            "allow_write": self.allow_write,
            "allow_disclosure": self.allow_disclosure,
            "allow_external": self.allow_external,
            "allow_destructive": self.allow_destructive,
            "expires_at": self.expires_at,
        }


def readonly_session_grant(owner_id: str) -> McpTokenGrant:
    """Default conservative grant for browser owner sessions without a scoped token."""

    return McpTokenGrant(
        token_id="",
        label="owner-session",
        owner_id=owner_id,
        domains=(),
        allow_write=False,
        allow_disclosure=False,
        allow_external=False,
        allow_destructive=False,
        expires_at="",
        is_scoped_token=False,
    )


class McpTokenStore:
    """Persistent store of scoped MCP tokens; plaintext is shown only on issue."""

    def __init__(self, data_dir: Path, max_tokens: int = MAX_MCP_TOKENS) -> None:
        self.path = Path(data_dir) / "mcp_tokens.json"
        self.max_tokens = max(1, int(max_tokens))
        self._tokens: list[dict[str, Any]] = self._load()
        self._last_flush = 0.0

    def entries(self, *, owner_id: str = "") -> list[dict[str, Any]]:
        rows = [
            item for item in self._tokens
            if not owner_id or str(item.get("owner_id") or "") == owner_id
        ]
        return [
            {
                "id": item["id"],
                "label": item["label"],
                "owner_id": item["owner_id"],
                "domains": list(item.get("domains") or []),
                "allow_write": bool(item.get("allow_write", False)),
                "allow_disclosure": bool(item.get("allow_disclosure", False)),
                "allow_external": bool(item.get("allow_external", False)),
                "allow_destructive": bool(item.get("allow_destructive", False)),
                "created_at": item["created_at"],
                "last_seen_at": item.get("last_seen_at", ""),
                "expires_at": item.get("expires_at", ""),
                "expired": self._is_expired(item),
            }
            for item in sorted(rows, key=lambda r: str(r.get("created_at") or ""), reverse=True)
        ]

    def issue(
        self,
        *,
        owner_id: str,
        label: str = "",
        domains: Iterable[object] | None = None,
        allow_write: bool = False,
        allow_disclosure: bool = False,
        allow_external: bool = False,
        allow_destructive: bool = False,
        expires_in_hours: int | None = None,
    ) -> tuple[str, dict[str, Any]]:
        owner = str(owner_id or "").strip()
        if not owner:
            raise ValueError("owner_id is required")
        normalized_domains = normalize_domains(domains)
        expires_at = ""
        if expires_in_hours is not None:
            if type(expires_in_hours) is not int or not (1 <= expires_in_hours <= 8760):
                raise ValueError("expires_in_hours must be an integer between 1 and 8760")
            expires_at = (
                (_now_utc() + timedelta(hours=expires_in_hours))
                .isoformat(timespec="seconds")
                .replace("+00:00", "Z")
            )
        plaintext = MCP_TOKEN_PREFIX + secrets.token_urlsafe(32)
        record: dict[str, Any] = {
            "id": secrets.token_hex(8),
            "label": _sanitize_label(label) or "MCP Client",
            "owner_id": owner,
            "digest": _digest(plaintext),
            "domains": list(normalized_domains),
            "allow_write": bool(allow_write),
            "allow_disclosure": bool(allow_disclosure),
            "allow_external": bool(allow_external),
            "allow_destructive": bool(allow_destructive),
            "created_at": _now_iso(),
            "last_seen_at": "",
            "expires_at": expires_at,
        }
        self._tokens.append(record)
        while len(self._tokens) > self.max_tokens:
            expired_rows = [r for r in self._tokens if r is not record and self._is_expired(r)]
            victim = (
                expired_rows[0]
                if expired_rows
                else min(
                    (r for r in self._tokens if r is not record),
                    key=lambda r: str(r.get("last_seen_at") or r.get("created_at") or ""),
                )
            )
            self._tokens.remove(victim)
        self._save()
        public_entry = next(row for row in self.entries() if row["id"] == record["id"])
        return plaintext, public_entry

    def verify(self, token: str) -> McpTokenGrant | None:
        candidate = str(token or "").strip()
        if not candidate or not candidate.startswith(MCP_TOKEN_PREFIX):
            return None
        digest = _digest(candidate)
        for item in self._tokens:
            stored = str(item.get("digest") or "")
            if stored and secrets.compare_digest(stored, digest):
                if self._is_expired(item):
                    return None
                self._touch(item)
                return McpTokenGrant(
                    token_id=str(item["id"]),
                    label=str(item.get("label") or ""),
                    owner_id=str(item.get("owner_id") or ""),
                    domains=tuple(str(d) for d in (item.get("domains") or []) if isinstance(d, str)),
                    allow_write=bool(item.get("allow_write", False)),
                    allow_disclosure=bool(item.get("allow_disclosure", False)),
                    allow_external=bool(item.get("allow_external", False)),
                    allow_destructive=bool(item.get("allow_destructive", False)),
                    expires_at=str(item.get("expires_at") or ""),
                    is_scoped_token=True,
                )
        return None

    def revoke(self, token_id: str, *, owner_id: str = "") -> bool:
        target = str(token_id or "").strip()
        if not target:
            return False
        before = len(self._tokens)
        self._tokens = [
            item for item in self._tokens
            if not (
                item.get("id") == target
                and (not owner_id or str(item.get("owner_id") or "") == owner_id)
            )
        ]
        if len(self._tokens) == before:
            return False
        self._save()
        return True

    @staticmethod
    def _is_expired(item: dict[str, Any]) -> bool:
        exp = _parse_iso(str(item.get("expires_at") or ""))
        return exp is not None and _now_utc() >= exp

    def _touch(self, item: dict[str, Any]) -> None:
        item["last_seen_at"] = _now_iso()
        now = time.monotonic()
        if now - self._last_flush >= LAST_SEEN_FLUSH_SECONDS:
            self._save()
            self._last_flush = now

    def _load(self) -> list[dict[str, Any]]:
        if not self.path.exists():
            return []
        try:
            raw = json.loads(self.path.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            logger.warning("Failed to load MCP token store %s; starting empty", self.path)
            return []
        items = raw.get("tokens") if isinstance(raw, dict) else None
        if not isinstance(items, list):
            return []
        return [dict(item) for item in items if isinstance(item, dict) and item.get("id") and item.get("digest")]

    def _save(self) -> None:
        tmp: Path | None = None
        try:
            self.path.parent.mkdir(parents=True, exist_ok=True)
            tmp = self.path.with_name(f"{self.path.name}.{secrets.token_hex(6)}.tmp")
            payload = json.dumps({"schema_version": 1, "tokens": self._tokens}, ensure_ascii=False, indent=2)
            tmp.write_text(payload, encoding="utf-8")
            if os.name == "posix":
                os.chmod(tmp, 0o600)
            os.replace(tmp, self.path)
            tmp = None
        except OSError:
            logger.warning("Failed to persist MCP token store %s", self.path, exc_info=True)
        finally:
            if tmp is not None:
                try:
                    tmp.unlink(missing_ok=True)
                except OSError:
                    pass


__all__ = [
    "FORBIDDEN_MCP_ACTIONS",
    "FORBIDDEN_MCP_DOMAINS",
    "MCP_TOKEN_PREFIX",
    "McpTokenGrant",
    "McpTokenStore",
    "normalize_domains",
    "readonly_session_grant",
]
