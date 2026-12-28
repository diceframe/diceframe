"""Cross-device game handoff synchronization service (PC <-> Android & WebDAV relay).

Design goals:
- Reuse DiceFrame's portable save package (``export_game_package`` / ``import_game_package``)
  without weakening its existing zip whitelist or single-save contracts.
- Bundle portable game memories (``memory.jsonl``) alongside ``save.zip`` inside a
  ``.dfhandoff.zip`` envelope keyed by a stable cross-device ``sync_id``.
- Compute a canonical ``content_sha256`` that ignores host-local slot identifiers
  (``game_key``, ``run_id``, ``gm_uid``, ``memory_namespace``) so importing a handoff
  package preserves an identical digest across devices until actual gameplay changes.
- Enforce 3-way conflict detection (``up_to_date`` / ``fast_forward`` / ``conflict``)
  with mandatory pre-overwrite backup snapshots under ``<data_dir>/handoff_backups/``.
- Support both peer-to-peer LAN/Tailscale HTTP handoff (via existing ``/api/pairing``)
  and optional end-to-end encrypted WebDAV snapshot relay (``DFHE1`` AES-256-GCM).
"""

from __future__ import annotations

import base64
from dataclasses import dataclass
from datetime import datetime, timezone
import hashlib
import io
import json
import logging
import os
from pathlib import Path
import re
import secrets
from typing import Any, Awaitable, Callable
from urllib.parse import quote
import zipfile

import aiohttp


logger = logging.getLogger("trpg.handoff")

HANDOFF_SCHEMA_VERSION = 1
MAX_HANDOFF_BYTES = 128 * 1024 * 1024
MAX_MEMORY_ENTRIES = 20000
MAX_BACKUP_FILES = 20

_ENCRYPTED_MAGIC = b"DFHE1"
_SYNC_ID_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._:-]{2,95}$")
_VOLATILE_STATE_KEYS = frozenset({"game_key", "run_id", "gm_uid", "memory_namespace"})


class HandoffError(Exception):
    """Structured error raised by handoff sync operations."""

    def __init__(
        self,
        code: str,
        message: str,
        *,
        status: int = 400,
        details: dict[str, Any] | None = None,
    ) -> None:
        super().__init__(message)
        self.code = code
        self.status = status
        self.details = details or {}


@dataclass(frozen=True)
class HandoffDependencies:
    data_dir: Path
    server_instance_id: Callable[[], str | None]
    list_games: Callable[[], dict[str, Any]]
    get_game_instance: Callable[[str], Any | None]
    save_game_instance: Callable[[Any], Awaitable[None]]
    export_game_package: Callable[[str], dict[str, Any]]
    import_game_package: Callable[[bytes], Awaitable[dict[str, Any]]]
    delete_game: Callable[[str], dict[str, Any]]
    export_game_memories: Callable[[str], list[dict[str, Any]]]
    replace_game_memories: Callable[[str, list[dict[str, Any]]], Awaitable[int]]


def _utc_now_iso() -> str:
    return datetime.now(timezone.utc).replace(microsecond=0).isoformat().replace("+00:00", "Z")


def _atomic_write_json(path: Path, payload: dict[str, Any]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(path.suffix + ".tmp")
    tmp.write_text(json.dumps(payload, ensure_ascii=False, indent=2), encoding="utf-8")
    os.replace(tmp, path)


def _normalize_url(raw: str) -> str:
    text = str(raw or "").strip().rstrip("/")
    if not text:
        return ""
    if not text.startswith(("http://", "https://")):
        text = "http://" + text
    return text


def _canonical_state_digest(save_zip_bytes: bytes, memory_entries: list[dict[str, Any]]) -> tuple[str, dict[str, Any]]:
    """Compute a host-independent SHA-256 digest for a game's gameplay state + chatlog + memories."""
    with zipfile.ZipFile(io.BytesIO(save_zip_bytes), "r") as zf:
        raw_state = json.loads(zf.read("state.json").decode("utf-8-sig"))
        chatlog_bytes = zf.read("chatlog.jsonl") if "chatlog.jsonl" in zf.namelist() else b""

    canonical_state = {k: v for k, v in raw_state.items() if k not in _VOLATILE_STATE_KEYS}
    # Normalize memories by content tuple so auto-increment IDs do not perturb hashes.
    canonical_memories = sorted(
        (
            str(m.get("entity") or ""),
            str(m.get("relation") or ""),
            str(m.get("value") or ""),
            str(m.get("status") or "active"),
            m.get("source_round"),
            str(m.get("memory_kind") or ""),
            str(m.get("visibility") or ""),
        )
        for m in memory_entries
    )
    h = hashlib.sha256()
    h.update(json.dumps(canonical_state, sort_keys=True, ensure_ascii=False, separators=(",", ":")).encode("utf-8"))
    h.update(b"\n--CHATLOG--\n")
    h.update(chatlog_bytes)
    h.update(b"\n--MEMORY--\n")
    h.update(json.dumps(canonical_memories, ensure_ascii=False, separators=(",", ":")).encode("utf-8"))
    return h.hexdigest(), raw_state


def encrypt_handoff_payload(raw_bytes: bytes, passphrase: str) -> bytes:
    """Encrypt handoff archive using PBKDF2-HMAC-SHA256 + AES-256-GCM (format DFHE1)."""
    if not passphrase:
        return raw_bytes
    from cryptography.hazmat.primitives import hashes
    from cryptography.hazmat.primitives.ciphers.aead import AESGCM
    from cryptography.hazmat.primitives.kdf.pbkdf2 import PBKDF2HMAC

    salt = secrets.token_bytes(16)
    nonce = secrets.token_bytes(12)
    kdf = PBKDF2HMAC(algorithm=hashes.SHA256(), length=32, salt=salt, iterations=200_000)
    key = kdf.derive(passphrase.encode("utf-8"))
    ciphertext = AESGCM(key).encrypt(nonce, raw_bytes, _ENCRYPTED_MAGIC)
    return _ENCRYPTED_MAGIC + salt + nonce + ciphertext


def decrypt_handoff_payload(payload: bytes, passphrase: str) -> bytes:
    """Decrypt a DFHE1 envelope or pass through unencrypted zip payloads."""
    if not payload.startswith(_ENCRYPTED_MAGIC):
        return payload
    if not passphrase:
        raise HandoffError("HANDOFF_PASSPHRASE_REQUIRED", "Encrypted handoff package requires passphrase", status=400)
    if len(payload) < len(_ENCRYPTED_MAGIC) + 16 + 12 + 16:
        raise HandoffError("HANDOFF_CORRUPT_ENVELOPE", "Encrypted handoff package is truncated", status=400)
    from cryptography.hazmat.primitives import hashes
    from cryptography.hazmat.primitives.ciphers.aead import AESGCM
    from cryptography.hazmat.primitives.kdf.pbkdf2 import PBKDF2HMAC

    offset = len(_ENCRYPTED_MAGIC)
    salt = payload[offset : offset + 16]
    nonce = payload[offset + 16 : offset + 28]
    ciphertext = payload[offset + 28 :]
    kdf = PBKDF2HMAC(algorithm=hashes.SHA256(), length=32, salt=salt, iterations=200_000)
    key = kdf.derive(passphrase.encode("utf-8"))
    try:
        return AESGCM(key).decrypt(nonce, ciphertext, _ENCRYPTED_MAGIC)
    except Exception as exc:
        raise HandoffError("HANDOFF_DECRYPT_FAILED", "Failed to decrypt handoff package (wrong passphrase or corrupted data)", status=400) from exc


def parse_handoff_zip(payload: bytes) -> tuple[dict[str, Any], bytes, list[dict[str, Any]]]:
    """Validate and extract (manifest, save_zip_bytes, memory_entries) from a .dfhandoff.zip."""
    if len(payload) > MAX_HANDOFF_BYTES:
        raise HandoffError("HANDOFF_TOO_LARGE", "Handoff package exceeds size limit", status=413)
    try:
        with zipfile.ZipFile(io.BytesIO(payload), "r") as zf:
            names = set(zf.namelist())
            for name in names:
                if "\\" in name or ".." in name or name.startswith("/"):
                    raise HandoffError("HANDOFF_INVALID_ARCHIVE", "Unsafe path in handoff archive", status=400)
            if "handoff_manifest.json" not in names or "save.zip" not in names:
                raise HandoffError("HANDOFF_INVALID_ARCHIVE", "Missing handoff_manifest.json or save.zip", status=400)
            manifest = json.loads(zf.read("handoff_manifest.json").decode("utf-8"))
            if not isinstance(manifest, dict) or manifest.get("schema_version") != HANDOFF_SCHEMA_VERSION:
                raise HandoffError("HANDOFF_UNSUPPORTED_SCHEMA", "Unsupported handoff schema version", status=400)
            sync_id = str(manifest.get("sync_id") or "")
            if not _SYNC_ID_RE.fullmatch(sync_id):
                raise HandoffError("HANDOFF_INVALID_SYNC_ID", "Invalid sync_id in handoff manifest", status=400)
            save_zip_bytes = zf.read("save.zip")
            memories: list[dict[str, Any]] = []
            if "memory.jsonl" in names:
                raw_lines = zf.read("memory.jsonl").decode("utf-8").splitlines()
                for line in raw_lines[:MAX_MEMORY_ENTRIES]:
                    text = line.strip()
                    if not text:
                        continue
                    obj = json.loads(text)
                    if isinstance(obj, dict):
                        memories.append(obj)
    except HandoffError:
        raise
    except (zipfile.BadZipFile, UnicodeDecodeError, ValueError) as exc:
        raise HandoffError("HANDOFF_INVALID_ARCHIVE", f"Invalid handoff zip: {exc}", status=400) from exc

    return manifest, save_zip_bytes, memories


class HandoffSyncService:
    """Manages cross-device game handoff state, conflict detection, LAN peer & WebDAV sync."""

    def __init__(self, deps: HandoffDependencies) -> None:
        self._deps = deps
        self._state_file = Path(deps.data_dir) / "handoff_sync.json"
        self._secrets_file = Path(deps.data_dir) / "handoff_secrets.json"
        self._backups_dir = Path(deps.data_dir) / "handoff_backups"

    # ---- Persistent local index & secret helpers ----

    def _load_state(self) -> dict[str, Any]:
        default = {
            "version": 1,
            "install_id": f"inst-{secrets.token_hex(8)}",
            "games": {},
            "peers": {},
            "webdav": {
                "enabled": False,
                "url": "",
                "username": "",
                "remote_dir": "diceframe-handoff",
                "encrypted": False,
            },
        }
        if not self._state_file.is_file():
            _atomic_write_json(self._state_file, default)
            return default
        try:
            loaded = json.loads(self._state_file.read_text(encoding="utf-8"))
            if isinstance(loaded, dict):
                loaded.setdefault("version", 1)
                loaded.setdefault("install_id", default["install_id"])
                loaded.setdefault("games", {})
                loaded.setdefault("peers", {})
                loaded.setdefault("webdav", default["webdav"])
                return loaded
        except (OSError, ValueError):
            logger.warning("Corrupt handoff_sync.json; resetting index")
        return default

    def _save_state(self, state: dict[str, Any]) -> None:
        _atomic_write_json(self._state_file, state)

    def _load_secrets(self) -> dict[str, str]:
        if not self._secrets_file.is_file():
            return {}
        try:
            data = json.loads(self._secrets_file.read_text(encoding="utf-8"))
            return {str(k): str(v) for k, v in data.items()} if isinstance(data, dict) else {}
        except (OSError, ValueError):
            return {}

    def _save_secrets(self, data: dict[str, str]) -> None:
        _atomic_write_json(self._secrets_file, data)
        try:
            os.chmod(self._secrets_file, 0o600)
        except OSError:
            pass

    def _sync_id_for_game(self, state: dict[str, Any], game_key: str) -> str:
        games_map: dict[str, Any] = state["games"]
        for sid, entry in games_map.items():
            if isinstance(entry, dict) and entry.get("game_key") == game_key:
                return sid
        sid = f"hs-{secrets.token_hex(8)}"
        games_map[sid] = {
            "game_key": game_key,
            "last_synced_sha256": "",
            "last_synced_round": 0,
            "last_synced_at": "",
            "peer_server_id": "",
        }
        self._save_state(state)
        return sid

    def _game_key_for_sync_id(self, state: dict[str, Any], sync_id: str) -> str:
        entry = state["games"].get(sync_id)
        if isinstance(entry, dict):
            gk = str(entry.get("game_key") or "")
            if gk and self._deps.get_game_instance(gk) is not None:
                return gk
        return ""

    def _prune_old_backups(self) -> None:
        if not self._backups_dir.is_dir():
            return
        files = sorted(self._backups_dir.glob("*.zip"), key=lambda p: p.stat().st_mtime, reverse=True)
        for stale in files[MAX_BACKUP_FILES:]:
            stale.unlink(missing_ok=True)

    def _write_pre_overwrite_backup(self, sync_id: str, game_key: str) -> str:
        exported = self._deps.export_game_package(game_key)
        if not exported.get("ok") or not exported.get("payload"):
            return ""
        self._backups_dir.mkdir(parents=True, exist_ok=True)
        ts = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%SZ")
        safe_sid = re.sub(r"[^A-Za-z0-9._-]", "_", sync_id)[:48]
        backup_path = self._backups_dir / f"{safe_sid}_{ts}.zip"
        backup_path.write_bytes(exported["payload"])
        self._prune_old_backups()
        return backup_path.name

    # ---- Catalog & Package Export/Import ----

    def build_local_catalog(self) -> dict[str, Any]:
        """List every active local game with its canonical handoff digest & sync_id."""
        state = self._load_state()
        raw_games = self._deps.list_games().get("games") or []
        items: list[dict[str, Any]] = []
        changed = False

        for item in raw_games:
            game_key = str(item.get("game_key") or "")
            if not game_key:
                continue
            exported = self._deps.export_game_package(game_key)
            if not exported.get("ok") or not exported.get("payload"):
                continue
            memories = self._deps.export_game_memories(game_key)
            digest, state_json = _canonical_state_digest(exported["payload"], memories)
            sid = None
            for existing_sid, meta in state["games"].items():
                if isinstance(meta, dict) and meta.get("game_key") == game_key:
                    sid = existing_sid
                    break
            if sid is None:
                sid = f"hs-{secrets.token_hex(8)}"
                state["games"][sid] = {
                    "game_key": game_key,
                    "last_synced_sha256": "",
                    "last_synced_round": 0,
                    "last_synced_at": "",
                    "peer_server_id": "",
                }
                changed = True
            meta = state["games"][sid]
            items.append(
                {
                    "sync_id": sid,
                    "game_key": game_key,
                    "world_name": str(state_json.get("world_name") or item.get("world_name") or ""),
                    "rule_name": str(state_json.get("rule_name") or item.get("rule_name") or ""),
                    "run_id": str(state_json.get("run_id") or ""),
                    "round_number": int(state_json.get("round_number") or 0),
                    "state_sha256": digest,
                    "last_synced_sha256": str(meta.get("last_synced_sha256") or ""),
                    "last_synced_at": str(meta.get("last_synced_at") or ""),
                    "memory_count": len(memories),
                }
            )
        if changed:
            self._save_state(state)

        return {
            "ok": True,
            "schema_version": HANDOFF_SCHEMA_VERSION,
            "server_instance_id": self._deps.server_instance_id() or "",
            "install_id": str(state.get("install_id") or ""),
            "games": items,
        }

    def export_handoff_package(self, identifier: str) -> tuple[bytes, dict[str, Any]]:
        """Build a portable .dfhandoff.zip for either a sync_id or a game_key."""
        state = self._load_state()
        game_key = self._game_key_for_sync_id(state, identifier)
        if game_key:
            sync_id = identifier
        else:
            if self._deps.get_game_instance(identifier) is None:
                raise HandoffError("HANDOFF_GAME_NOT_FOUND", "Target game not found", status=404)
            game_key = identifier
            sync_id = self._sync_id_for_game(state, game_key)

        exported = self._deps.export_game_package(game_key)
        if not exported.get("ok") or not exported.get("payload"):
            raise HandoffError(
                str(exported.get("error_code") or "HANDOFF_EXPORT_FAILED"),
                str(exported.get("error") or "Failed to export game package"),
                status=int(exported.get("status") or 500),
            )
        save_zip_bytes: bytes = exported["payload"]
        memories = self._deps.export_game_memories(game_key)
        digest, state_json = _canonical_state_digest(save_zip_bytes, memories)
        meta = state["games"].get(sync_id) or {}

        manifest = {
            "schema_version": HANDOFF_SCHEMA_VERSION,
            "sync_id": sync_id,
            "source_server_id": self._deps.server_instance_id() or "",
            "game_key": game_key,
            "world_name": str(state_json.get("world_name") or ""),
            "rule_name": str(state_json.get("rule_name") or ""),
            "run_id": str(state_json.get("run_id") or ""),
            "round_number": int(state_json.get("round_number") or 0),
            "state_sha256": digest,
            "base_state_sha256": str(meta.get("last_synced_sha256") or ""),
            "memory_count": len(memories),
            "exported_at": _utc_now_iso(),
        }

        buf = io.BytesIO()
        with zipfile.ZipFile(buf, "w", compression=zipfile.ZIP_DEFLATED) as zf:
            zf.writestr("handoff_manifest.json", json.dumps(manifest, ensure_ascii=False, indent=2))
            zf.writestr("save.zip", save_zip_bytes)
            if memories:
                lines = "\n".join(json.dumps(entry, ensure_ascii=False) for entry in memories) + "\n"
                zf.writestr("memory.jsonl", lines.encode("utf-8"))
        return buf.getvalue(), manifest

    def _classify_import(
        self,
        state: dict[str, Any],
        manifest: dict[str, Any],
        incoming_digest: str,
    ) -> tuple[str, dict[str, Any]]:
        sync_id = str(manifest["sync_id"])
        existing_key = self._game_key_for_sync_id(state, sync_id)
        if not existing_key:
            return "create", {}

        exported = self._deps.export_game_package(existing_key)
        if not exported.get("ok") or not exported.get("payload"):
            return "create", {}
        local_memories = self._deps.export_game_memories(existing_key)
        local_digest, local_state_json = _canonical_state_digest(exported["payload"], local_memories)
        meta = state["games"].get(sync_id) or {}
        last_synced = str(meta.get("last_synced_sha256") or "")
        incoming_base = str(manifest.get("base_state_sha256") or "")

        local_summary = {
            "game_key": existing_key,
            "world_name": str(local_state_json.get("world_name") or ""),
            "round_number": int(local_state_json.get("round_number") or 0),
            "state_sha256": local_digest,
            "last_synced_sha256": last_synced,
            "memory_count": len(local_memories),
        }

        if local_digest == incoming_digest:
            return "up_to_date", local_summary
        if (last_synced and local_digest == last_synced) or (incoming_base and incoming_base == local_digest):
            return "fast_forward", local_summary
        return "conflict", local_summary

    async def import_handoff_package(
        self,
        payload: bytes,
        *,
        strategy: str = "fast_forward",
        owner_uid: str = "",
    ) -> dict[str, Any]:
        """Import a .dfhandoff.zip with 3-way conflict check, memory restore & pre-overwrite backup."""
        if strategy not in ("fast_forward", "overwrite", "copy"):
            raise HandoffError("HANDOFF_INVALID_STRATEGY", "strategy must be fast_forward, overwrite, or copy", status=400)

        manifest, save_zip_bytes, memories = parse_handoff_zip(payload)
        incoming_digest, _ = _canonical_state_digest(save_zip_bytes, memories)
        sync_id = str(manifest["sync_id"])
        state = self._load_state()
        action, local_summary = self._classify_import(state, manifest, incoming_digest)

        if action == "up_to_date" and strategy != "copy":
            return {
                "ok": True,
                "action": "up_to_date",
                "sync_id": sync_id,
                "game_key": local_summary["game_key"],
                "round_number": local_summary["round_number"],
                "memory_count": local_summary["memory_count"],
                "backup_file": "",
            }

        if action == "conflict" and strategy == "fast_forward":
            raise HandoffError(
                "HANDOFF_CONFLICT",
                "Both devices have diverged since the last sync; choose overwrite or copy",
                status=409,
                details={
                    "sync_id": sync_id,
                    "local": local_summary,
                    "incoming": {
                        "world_name": manifest.get("world_name", ""),
                        "round_number": int(manifest.get("round_number") or 0),
                        "state_sha256": incoming_digest,
                        "memory_count": len(memories),
                        "exported_at": manifest.get("exported_at", ""),
                    },
                },
            )

        existing_key = local_summary.get("game_key", "") if strategy != "copy" else ""
        backup_file = ""
        if existing_key:
            backup_file = self._write_pre_overwrite_backup(sync_id, existing_key)

        imported = await self._deps.import_game_package(save_zip_bytes)
        if not imported.get("ok") or not imported.get("game_key"):
            raise HandoffError(
                str(imported.get("error_code") or "HANDOFF_IMPORT_FAILED"),
                str(imported.get("error") or "Failed to import save package"),
                status=400,
            )

        new_game_key = str(imported["game_key"])
        if owner_uid:
            inst = self._deps.get_game_instance(new_game_key)
            if inst is not None and str(getattr(inst, "gm_uid", "") or "") != owner_uid:
                inst.gm_uid = owner_uid
                await self._deps.save_game_instance(inst)

        restored_memories = await self._deps.replace_game_memories(new_game_key, memories)

        target_sync_id = f"hs-{secrets.token_hex(8)}" if strategy == "copy" else sync_id
        if existing_key and existing_key != new_game_key:
            try:
                self._deps.delete_game(existing_key)
            except Exception:
                logger.exception("Failed to remove superseded local game slot %s", existing_key)

        state = self._load_state()
        state["games"][target_sync_id] = {
            "game_key": new_game_key,
            "last_synced_sha256": incoming_digest,
            "last_synced_round": int(manifest.get("round_number") or 0),
            "last_synced_at": _utc_now_iso(),
            "peer_server_id": str(manifest.get("source_server_id") or ""),
            "world_name": str(manifest.get("world_name") or ""),
        }
        self._save_state(state)

        return {
            "ok": True,
            "action": "copied" if strategy == "copy" else ("overwritten" if existing_key else "created"),
            "sync_id": target_sync_id,
            "game_key": new_game_key,
            "round_number": int(manifest.get("round_number") or 0),
            "memory_count": restored_memories,
            "backup_file": backup_file,
        }

    # ---- LAN / Direct Peer Management & Sync ----

    def list_peers(self) -> list[dict[str, Any]]:
        state = self._load_state()
        result: list[dict[str, Any]] = []
        for pid, peer in state["peers"].items():
            if not isinstance(peer, dict):
                continue
            result.append(
                {
                    "id": pid,
                    "label": str(peer.get("label") or ""),
                    "url": str(peer.get("url") or ""),
                    "server_instance_id": str(peer.get("server_instance_id") or ""),
                    "supports_handoff": bool(peer.get("supports_handoff", True)),
                    "paired_at": str(peer.get("paired_at") or ""),
                }
            )
        return result

    def delete_peer(self, peer_id: str) -> bool:
        state = self._load_state()
        removed = state["peers"].pop(peer_id, None) is not None
        if removed:
            self._save_state(state)
        sec = self._load_secrets()
        if sec.pop(f"peer:{peer_id}", None) is not None:
            self._save_secrets(sec)
        return removed

    async def pair_with_peer(
        self,
        *,
        url: str,
        code: str = "",
        access_password: str = "",
        label: str = "",
    ) -> dict[str, Any]:
        """Pair with a remote DiceFrame host using a one-time pairing code or master password."""
        base_url = _normalize_url(url)
        if not base_url:
            raise HandoffError("HANDOFF_PEER_URL_INVALID", "Peer URL is required", status=400)

        state = self._load_state()
        install_id = str(state["install_id"])
        token = ""
        peer_label = label.strip() or base_url

        timeout = aiohttp.ClientTimeout(total=15)
        async with aiohttp.ClientSession(timeout=timeout) as session:
            if code.strip():
                async with session.post(
                    f"{base_url}/api/pairing/claim",
                    json={"code": code.strip(), "label": "DiceFrame Handoff", "install_id": install_id},
                    headers={"X-TRPG-Confirm": "true"},
                ) as resp:
                    body = await resp.json(content_type=None)
                    if resp.status != 200 or not body.get("ok"):
                        raise HandoffError(
                            str(body.get("error_code") or "HANDOFF_PAIRING_FAILED"),
                            str(body.get("error") or f"Pairing failed with HTTP {resp.status}"),
                            status=400,
                        )
                    token = str(body.get("token") or "")
            else:
                token = access_password.strip()

            headers = {"X-TRPG-Confirm": "true"}
            if token:
                headers["Authorization"] = f"Bearer {token}"

            async with session.get(f"{base_url}/api/config", headers=headers) as resp:
                if resp.status != 200:
                    raise HandoffError("HANDOFF_PEER_UNREACHABLE", f"Peer /api/config returned HTTP {resp.status}", status=502)
                cfg = await resp.json(content_type=None)
                server_id = str(cfg.get("server_instance_id") or "")

            supports_handoff = False
            async with session.get(f"{base_url}/api/sync/handoff/catalog", headers=headers) as resp:
                if resp.status == 200:
                    supports_handoff = True

        peer_id = f"peer-{secrets.token_hex(6)}"
        # Reuse existing entry if same server_instance_id
        if server_id:
            for existing_id, meta in list(state["peers"].items()):
                if isinstance(meta, dict) and meta.get("server_instance_id") == server_id:
                    peer_id = existing_id
                    break

        state["peers"][peer_id] = {
            "label": peer_label,
            "url": base_url,
            "server_instance_id": server_id,
            "supports_handoff": supports_handoff,
            "paired_at": _utc_now_iso(),
        }
        self._save_state(state)

        sec = self._load_secrets()
        sec[f"peer:{peer_id}"] = token
        self._save_secrets(sec)

        return {
            "ok": True,
            "peer": {
                "id": peer_id,
                "label": peer_label,
                "url": base_url,
                "server_instance_id": server_id,
                "supports_handoff": supports_handoff,
            },
        }

    def _peer_connection(self, peer_id: str) -> tuple[str, dict[str, str], dict[str, Any]]:
        state = self._load_state()
        peer = state["peers"].get(peer_id)
        if not isinstance(peer, dict) or not peer.get("url"):
            raise HandoffError("HANDOFF_PEER_NOT_FOUND", "Paired peer not found", status=404)
        token = self._load_secrets().get(f"peer:{peer_id}", "")
        headers = {"X-TRPG-Confirm": "true"}
        if token:
            headers["Authorization"] = f"Bearer {token}"
        return str(peer["url"]).rstrip("/"), headers, peer

    @staticmethod
    def _compare_catalogs(
        local_games: list[dict[str, Any]],
        remote_games: list[dict[str, Any]],
    ) -> list[dict[str, Any]]:
        local_by_sid = {g["sync_id"]: g for g in local_games}
        remote_by_sid = {g["sync_id"]: g for g in remote_games}
        all_sids = sorted(set(local_by_sid) | set(remote_by_sid))
        rows: list[dict[str, Any]] = []

        for sid in all_sids:
            loc = local_by_sid.get(sid)
            rem = remote_by_sid.get(sid)
            if loc and not rem:
                status = "local_only"
            elif rem and not loc:
                status = "remote_only"
            else:
                assert loc is not None and rem is not None
                loc_sha = str(loc.get("state_sha256") or "")
                rem_sha = str(rem.get("state_sha256") or "")
                loc_last = str(loc.get("last_synced_sha256") or "")
                rem_last = str(rem.get("last_synced_sha256") or "")
                rem_base = str(rem.get("base_state_sha256") or "")
                if loc_sha and loc_sha == rem_sha:
                    status = "up_to_date"
                elif (
                    (loc_last and loc_sha == loc_last)
                    or (rem_base and rem_base == loc_sha)
                    or (rem_last and rem_last == loc_sha)
                ):
                    status = "remote_newer"
                elif (loc_last and rem_sha == loc_last) or (rem_last and rem_sha == rem_last):
                    status = "local_newer"
                else:
                    status = "conflict"
            rows.append(
                {
                    "sync_id": sid,
                    "world_name": (loc or rem or {}).get("world_name", ""),
                    "rule_name": (loc or rem or {}).get("rule_name", ""),
                    "status": status,
                    "local": loc,
                    "remote": rem,
                }
            )
        return rows

    async def compare_with_peer(self, peer_id: str) -> dict[str, Any]:
        base_url, headers, peer = self._peer_connection(peer_id)
        local_catalog = self.build_local_catalog()
        timeout = aiohttp.ClientTimeout(total=20)
        async with aiohttp.ClientSession(timeout=timeout) as session:
            async with session.get(f"{base_url}/api/sync/handoff/catalog", headers=headers) as resp:
                if resp.status == 200:
                    remote_catalog = await resp.json(content_type=None)
                    return {
                        "ok": True,
                        "mode": "handoff",
                        "peer_id": peer_id,
                        "peer_label": peer.get("label", ""),
                        "items": self._compare_catalogs(
                            local_catalog["games"],
                            remote_catalog.get("games") or [],
                        ),
                    }
                if resp.status == 401 or resp.status == 403:
                    raise HandoffError("HANDOFF_PEER_UNAUTHORIZED", "Peer rejected credentials", status=403)
                # Legacy peer fallback: list remote /api/games
                async with session.get(f"{base_url}/api/games", headers=headers) as legacy_resp:
                    if legacy_resp.status != 200:
                        raise HandoffError("HANDOFF_PEER_UNREACHABLE", f"Peer returned HTTP {legacy_resp.status}", status=502)
                    legacy_data = await legacy_resp.json(content_type=None)
                    remote_legacy = [
                        {
                            "sync_id": str(g.get("game_key") or ""),
                            "game_key": str(g.get("game_key") or ""),
                            "world_name": str(g.get("world_name") or ""),
                            "rule_name": str(g.get("rule_name") or ""),
                            "round_number": int(g.get("round_number") or 0),
                            "state_sha256": "",
                            "memory_count": 0,
                        }
                        for g in (legacy_data.get("games") or [])
                    ]
                    return {
                        "ok": True,
                        "mode": "legacy_compat",
                        "peer_id": peer_id,
                        "peer_label": peer.get("label", ""),
                        "items": self._compare_catalogs(local_catalog["games"], remote_legacy),
                    }

    async def pull_from_peer(
        self,
        peer_id: str,
        sync_id: str,
        *,
        strategy: str = "fast_forward",
        owner_uid: str = "",
    ) -> dict[str, Any]:
        base_url, headers, _ = self._peer_connection(peer_id)
        timeout = aiohttp.ClientTimeout(total=120)
        async with aiohttp.ClientSession(timeout=timeout) as session:
            async with session.get(
                f"{base_url}/api/sync/handoff/packages/{quote(sync_id, safe='')}",
                headers=headers,
            ) as resp:
                if resp.status == 200:
                    payload = await resp.read()
                    return await self.import_handoff_package(payload, strategy=strategy, owner_uid=owner_uid)
                if resp.status == 404:
                    # Legacy PC export fallback
                    async with session.get(
                        f"{base_url}/api/games/{quote(sync_id, safe='')}/export",
                        headers=headers,
                    ) as leg_resp:
                        if leg_resp.status != 200:
                            raise HandoffError("HANDOFF_PULL_FAILED", f"Peer export failed (HTTP {leg_resp.status})", status=502)
                        save_zip = await leg_resp.read()
                        imported = await self._deps.import_game_package(save_zip)
                        if not imported.get("ok"):
                            raise HandoffError("HANDOFF_IMPORT_FAILED", str(imported.get("error") or "Import failed"), status=400)
                        new_key = str(imported["game_key"])
                        if owner_uid:
                            inst = self._deps.get_game_instance(new_key)
                            if inst is not None and str(getattr(inst, "gm_uid", "") or "") != owner_uid:
                                inst.gm_uid = owner_uid
                                await self._deps.save_game_instance(inst)
                        return {"ok": True, "action": "created_legacy", "game_key": new_key}
                body = await resp.text()
                raise HandoffError("HANDOFF_PULL_FAILED", f"Peer pull failed (HTTP {resp.status}): {body[:200]}", status=502)

    async def push_to_peer(
        self,
        peer_id: str,
        identifier: str,
        *,
        strategy: str = "fast_forward",
    ) -> dict[str, Any]:
        base_url, headers, _ = self._peer_connection(peer_id)
        payload, manifest = self.export_handoff_package(identifier)
        timeout = aiohttp.ClientTimeout(total=120)
        async with aiohttp.ClientSession(timeout=timeout) as session:
            form = aiohttp.FormData()
            form.add_field("file", payload, filename=f"{manifest['sync_id']}.dfhandoff.zip", content_type="application/zip")
            async with session.post(
                f"{base_url}/api/sync/handoff/packages/import?strategy={quote(strategy, safe='')}",
                data=form,
                headers=headers,
            ) as resp:
                body = await resp.json(content_type=None)
                if resp.status == 409:
                    raise HandoffError(
                        "HANDOFF_CONFLICT",
                        str(body.get("error") or "Remote peer detected a sync conflict"),
                        status=409,
                        details=body.get("details") if isinstance(body, dict) else {},
                    )
                if resp.status != 200 or not body.get("ok"):
                    raise HandoffError(
                        str(body.get("error_code") or "HANDOFF_PUSH_FAILED"),
                        str(body.get("error") or f"Peer push failed (HTTP {resp.status})"),
                        status=resp.status if 400 <= resp.status < 500 else 502,
                    )

        # Mark our local game as synced at this digest so future edits fast-forward cleanly.
        state = self._load_state()
        sync_id = manifest["sync_id"]
        entry = state["games"].get(sync_id)
        if isinstance(entry, dict):
            entry["last_synced_sha256"] = manifest["state_sha256"]
            entry["last_synced_round"] = manifest["round_number"]
            entry["last_synced_at"] = _utc_now_iso()
            self._save_state(state)

        return {"ok": True, "sync_id": sync_id, "remote": body}

    # ---- WebDAV Encrypted Snapshot Relay ----

    def get_webdav_config(self) -> dict[str, Any]:
        state = self._load_state()
        cfg = dict(state.get("webdav") or {})
        sec = self._load_secrets()
        return {
            "enabled": bool(cfg.get("enabled", False)),
            "url": str(cfg.get("url") or ""),
            "username": str(cfg.get("username") or ""),
            "remote_dir": str(cfg.get("remote_dir") or "diceframe-handoff"),
            "encrypted": bool(cfg.get("encrypted", False)),
            "password_configured": bool(sec.get("webdav:password")),
            "passphrase_configured": bool(sec.get("webdav:passphrase")),
        }

    def save_webdav_config(self, body: dict[str, Any]) -> dict[str, Any]:
        state = self._load_state()
        sec = self._load_secrets()
        url = _normalize_url(str(body.get("url") or ""))
        remote_dir = str(body.get("remote_dir") or "diceframe-handoff").strip().strip("/") or "diceframe-handoff"
        if ".." in remote_dir or "\\" in remote_dir:
            raise HandoffError("HANDOFF_WEBDAV_INVALID_DIR", "Invalid WebDAV remote_dir", status=400)
        enabled = bool(body.get("enabled", bool(url)))
        encrypted = bool(body.get("encrypted", False))
        state["webdav"] = {
            "enabled": enabled,
            "url": url,
            "username": str(body.get("username") or "").strip(),
            "remote_dir": remote_dir,
            "encrypted": encrypted,
        }
        if "password" in body and body["password"] is not None:
            pw = str(body["password"])
            if pw:
                sec["webdav:password"] = pw
            else:
                sec.pop("webdav:password", None)
        if "passphrase" in body and body["passphrase"] is not None:
            pp = str(body["passphrase"])
            if pp:
                sec["webdav:passphrase"] = pp
            else:
                sec.pop("webdav:passphrase", None)
        self._save_state(state)
        self._save_secrets(sec)
        return {"ok": True, "webdav": self.get_webdav_config()}

    def _webdav_params(self) -> tuple[str, str, dict[str, str], bool, str]:
        state = self._load_state()
        cfg = state.get("webdav") or {}
        url = str(cfg.get("url") or "").rstrip("/")
        if not cfg.get("enabled") or not url:
            raise HandoffError("HANDOFF_WEBDAV_NOT_CONFIGURED", "WebDAV relay is not configured", status=400)
        remote_dir = str(cfg.get("remote_dir") or "diceframe-handoff").strip("/")
        username = str(cfg.get("username") or "")
        sec = self._load_secrets()
        password = sec.get("webdav:password", "")
        headers: dict[str, str] = {}
        if username:
            token = base64.b64encode(f"{username}:{password}".encode("utf-8")).decode("ascii")
            headers["Authorization"] = f"Basic {token}"
        encrypted = bool(cfg.get("encrypted", False))
        passphrase = sec.get("webdav:passphrase", "")
        if encrypted and not passphrase:
            raise HandoffError("HANDOFF_PASSPHRASE_REQUIRED", "WebDAV encryption enabled without passphrase", status=400)
        return url, remote_dir, headers, encrypted, passphrase

    async def _webdav_ensure_dirs(self, session: aiohttp.ClientSession, base_url: str, remote_dir: str) -> None:
        parts = [p for p in remote_dir.split("/") if p] + ["saves"]
        current = base_url
        for part in parts:
            current = f"{current}/{quote(part, safe='')}"
            async with session.request("MKCOL", current) as resp:
                if resp.status not in (200, 201, 204, 301, 405, 409):
                    raise HandoffError("HANDOFF_WEBDAV_ERROR", f"MKCOL {part} failed (HTTP {resp.status})", status=502)

    async def _webdav_read_index(self, session: aiohttp.ClientSession, base_url: str, remote_dir: str) -> dict[str, Any]:
        index_url = f"{base_url}/{quote(remote_dir, safe='/')}/index.json"
        async with session.get(index_url) as resp:
            if resp.status == 404:
                return {"schema_version": HANDOFF_SCHEMA_VERSION, "games": {}}
            if resp.status != 200:
                raise HandoffError("HANDOFF_WEBDAV_ERROR", f"Read WebDAV index failed (HTTP {resp.status})", status=502)
            data = await resp.json(content_type=None)
            if not isinstance(data, dict):
                return {"schema_version": HANDOFF_SCHEMA_VERSION, "games": {}}
            data.setdefault("games", {})
            return data

    async def _webdav_write_index(
        self,
        session: aiohttp.ClientSession,
        base_url: str,
        remote_dir: str,
        index_data: dict[str, Any],
    ) -> None:
        index_url = f"{base_url}/{quote(remote_dir, safe='/')}/index.json"
        raw = json.dumps(index_data, ensure_ascii=False, indent=2).encode("utf-8")
        async with session.put(index_url, data=raw, headers={"Content-Type": "application/json"}) as resp:
            if resp.status not in (200, 201, 204):
                raise HandoffError("HANDOFF_WEBDAV_ERROR", f"Write WebDAV index failed (HTTP {resp.status})", status=502)

    async def compare_with_webdav(self) -> dict[str, Any]:
        base_url, remote_dir, headers, _, _ = self._webdav_params()
        local_catalog = self.build_local_catalog()
        timeout = aiohttp.ClientTimeout(total=30)
        async with aiohttp.ClientSession(headers=headers, timeout=timeout) as session:
            index_data = await self._webdav_read_index(session, base_url, remote_dir)
        remote_games = [v for v in (index_data.get("games") or {}).values() if isinstance(v, dict) and v.get("sync_id")]
        return {
            "ok": True,
            "mode": "webdav",
            "items": self._compare_catalogs(local_catalog["games"], remote_games),
        }

    async def push_to_webdav(
        self,
        identifier: str,
        *,
        strategy: str = "fast_forward",
    ) -> dict[str, Any]:
        base_url, remote_dir, headers, encrypted, passphrase = self._webdav_params()
        payload, manifest = self.export_handoff_package(identifier)
        sync_id = manifest["sync_id"]
        wire_bytes = encrypt_handoff_payload(payload, passphrase) if encrypted else payload
        wire_sha = hashlib.sha256(wire_bytes).hexdigest()

        timeout = aiohttp.ClientTimeout(total=120)
        async with aiohttp.ClientSession(headers=headers, timeout=timeout) as session:
            await self._webdav_ensure_dirs(session, base_url, remote_dir)
            index_data = await self._webdav_read_index(session, base_url, remote_dir)
            existing = (index_data.get("games") or {}).get(sync_id)
            if isinstance(existing, dict) and strategy == "fast_forward":
                remote_sha = str(existing.get("state_sha256") or "")
                local_base = str(manifest.get("base_state_sha256") or "")
                if remote_sha and remote_sha != manifest["state_sha256"] and remote_sha != local_base:
                    raise HandoffError(
                        "HANDOFF_CONFLICT",
                        "WebDAV snapshot has diverged; choose overwrite to replace it",
                        status=409,
                        details={"sync_id": sync_id, "remote": existing, "local": manifest},
                    )

            ext = "dfhandoff.enc" if encrypted else "dfhandoff.zip"
            blob_rel = f"saves/{sync_id}.{ext}"
            blob_url = f"{base_url}/{quote(remote_dir, safe='/')}/{blob_rel}"
            async with session.put(blob_url, data=wire_bytes, headers={"Content-Type": "application/octet-stream"}) as resp:
                if resp.status not in (200, 201, 204):
                    raise HandoffError("HANDOFF_WEBDAV_ERROR", f"Upload snapshot failed (HTTP {resp.status})", status=502)

            index_data.setdefault("games", {})[sync_id] = {
                **manifest,
                "blob_path": blob_rel,
                "encrypted": encrypted,
                "wire_sha256": wire_sha,
                "wire_bytes": len(wire_bytes),
            }
            await self._webdav_write_index(session, base_url, remote_dir, index_data)

        state = self._load_state()
        entry = state["games"].get(sync_id)
        if isinstance(entry, dict):
            entry["last_synced_sha256"] = manifest["state_sha256"]
            entry["last_synced_round"] = manifest["round_number"]
            entry["last_synced_at"] = _utc_now_iso()
            self._save_state(state)

        return {
            "ok": True,
            "sync_id": sync_id,
            "encrypted": encrypted,
            "wire_bytes": len(wire_bytes),
            "round_number": manifest["round_number"],
        }

    async def pull_from_webdav(
        self,
        sync_id: str,
        *,
        strategy: str = "fast_forward",
        owner_uid: str = "",
    ) -> dict[str, Any]:
        base_url, remote_dir, headers, _, passphrase = self._webdav_params()
        timeout = aiohttp.ClientTimeout(total=120)
        async with aiohttp.ClientSession(headers=headers, timeout=timeout) as session:
            index_data = await self._webdav_read_index(session, base_url, remote_dir)
            meta = (index_data.get("games") or {}).get(sync_id)
            if not isinstance(meta, dict) or not meta.get("blob_path"):
                raise HandoffError("HANDOFF_GAME_NOT_FOUND", "Snapshot not found in WebDAV index", status=404)
            blob_url = f"{base_url}/{quote(remote_dir, safe='/')}/{meta['blob_path']}"
            async with session.get(blob_url) as resp:
                if resp.status != 200:
                    raise HandoffError("HANDOFF_WEBDAV_ERROR", f"Download snapshot failed (HTTP {resp.status})", status=502)
                wire_bytes = await resp.read()

        expected_sha = str(meta.get("wire_sha256") or "")
        if expected_sha and hashlib.sha256(wire_bytes).hexdigest() != expected_sha:
            raise HandoffError("HANDOFF_CHECKSUM_MISMATCH", "WebDAV snapshot SHA-256 mismatch", status=502)

        raw_zip = decrypt_handoff_payload(wire_bytes, passphrase)
        return await self.import_handoff_package(raw_zip, strategy=strategy, owner_uid=owner_uid)
