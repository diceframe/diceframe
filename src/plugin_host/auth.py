"""Plugin HTTP API token issuance, authentication, and stream-revocation checks."""

from __future__ import annotations

import hashlib
import hmac
import json
import secrets
from collections.abc import Callable, Mapping
from pathlib import Path
from typing import Any

from . import package_io
from .models import PluginRuntime
from .policy import effective_plugin_permissions


class PluginApiAuth:
    """Manage per-plugin HTTP API tokens and permission-gated authentication."""

    def __init__(
        self,
        data_dir: Path,
        plugins: Mapping[str, PluginRuntime] | Callable[[], Mapping[str, PluginRuntime]],
        tokens: dict[str, str] | Callable[[], dict[str, str]],
    ) -> None:
        self._data_dir = data_dir
        self._plugins_source = plugins
        # Resolve the host's plugins/token dicts dynamically so callers or tests
        # that replace host.plugins / host._api_tokens stay in sync.
        self._tokens_source = tokens

    @property
    def _plugins(self) -> Mapping[str, PluginRuntime]:
        return self._plugins_source() if callable(self._plugins_source) else self._plugins_source

    @property
    def _api_tokens(self) -> dict[str, str]:
        return self._tokens_source() if callable(self._tokens_source) else self._tokens_source

    def token_for(self, plugin_id: str) -> str:
        if plugin_id in self._api_tokens:
            return self._api_tokens[plugin_id]
        path = self._data_dir / plugin_id / "auth.json"
        token = ""
        if path.exists():
            loaded = json.loads(path.read_text(encoding="utf-8"))
            if isinstance(loaded, dict):
                token = str(loaded.get("api_token") or "").strip()
        if not token:
            token = secrets.token_urlsafe(32)
            path.parent.mkdir(parents=True, exist_ok=True)
            package_io._atomic_json(path, {"api_token": token})
        self._api_tokens[plugin_id] = token
        return token

    def revoke(self, plugin_id: str) -> None:
        self._api_tokens.pop(plugin_id, None)

    def authenticate_api_token(self, token: str) -> dict[str, Any] | None:
        candidate = str(token or "").strip()
        if not candidate:
            return None
        for plugin_id, expected in self._api_tokens.items():
            if hmac.compare_digest(candidate, expected):
                runtime = self._plugins.get(plugin_id)
                if runtime is None:
                    continue
                permissions = effective_plugin_permissions(runtime.manifest, runtime.schema)
                if "diceframe.http" in permissions:
                    return {
                        "plugin_id": plugin_id,
                        "plugin_type": str(runtime.manifest.get("plugin_type") or "").strip(),
                        "permissions": permissions,
                    }
        return None

    def api_token_active(self, plugin_id: str, token_digest: str) -> bool:
        """Whether an open stream admitted with ``plugin_id``'s API token may continue.

        ``token_digest`` is the SHA-256 hex digest of the token the stream was
        admitted with; the plaintext is not kept. The plugin must still be
        installed, still hold a token with that digest and still have
        ``diceframe.http`` (as :meth:`authenticate_api_token` requires).

        This is stricter than admission: a plugin that is disabled and has no
        running process is treated as turned off, even though its token would
        still authenticate a new request. An enabled plugin between restarts,
        or one started from the UI switch without being enabled, stays active.
        """
        expected = self._api_tokens.get(plugin_id)
        runtime = self._plugins.get(plugin_id)
        if not expected or not token_digest or runtime is None:
            return False
        expected_digest = hashlib.sha256(expected.encode("utf-8")).hexdigest()
        if not hmac.compare_digest(expected_digest, str(token_digest)):
            return False
        permissions = effective_plugin_permissions(runtime.manifest, runtime.schema)
        if "diceframe.http" not in permissions:
            return False
        process_running = bool(runtime.process and runtime.process.returncode is None)
        return bool(runtime.config.get("enabled") or process_running)
