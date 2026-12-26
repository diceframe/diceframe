"""Service layer for owner-only local guest relay sessions and URL/path policy."""

from __future__ import annotations

from dataclasses import dataclass, field
import hashlib
import hmac
import secrets
import time
from urllib.parse import parse_qs, quote, unquote, urlsplit

MAX_INVITE_URL_CHARS = 8192
MAX_SESSIONS = 32
SESSION_TTL_SECONDS = 12 * 3600


@dataclass
class GuestRelaySession:
    session_id: str
    stream_token_digest: str
    remote_base: str
    remote_origin: str
    game_key: str
    trust_self_signed: bool = False
    created_at: float = field(default_factory=time.monotonic)
    last_used_at: float = field(default_factory=time.monotonic)


class GuestRelayStore:
    def __init__(self, ttl_seconds: int = SESSION_TTL_SECONDS, max_sessions: int = MAX_SESSIONS) -> None:
        self._ttl = max(60, int(ttl_seconds))
        self._max = max(4, int(max_sessions))
        self._sessions: dict[str, GuestRelaySession] = {}

    @staticmethod
    def _digest(token: str) -> str:
        return hashlib.sha256(str(token or "").encode("utf-8")).hexdigest()

    def _purge(self, now: float) -> None:
        expired = [sid for sid, item in self._sessions.items() if now - item.last_used_at > self._ttl]
        for sid in expired:
            self._sessions.pop(sid, None)
        while len(self._sessions) >= self._max:
            oldest = min(self._sessions, key=lambda sid: self._sessions[sid].last_used_at)
            self._sessions.pop(oldest, None)

    def create(
        self,
        *,
        remote_base: str,
        remote_origin: str,
        game_key: str,
        trust_self_signed: bool = False,
    ) -> tuple[GuestRelaySession, str]:
        now = time.monotonic()
        self._purge(now)
        session_id = secrets.token_urlsafe(18)
        stream_token = secrets.token_urlsafe(24)
        session = GuestRelaySession(
            session_id=session_id,
            stream_token_digest=self._digest(stream_token),
            remote_base=remote_base,
            remote_origin=remote_origin,
            game_key=game_key,
            trust_self_signed=trust_self_signed,
            created_at=now,
            last_used_at=now,
        )
        self._sessions[session_id] = session
        return session, stream_token

    def get(self, session_id: str) -> GuestRelaySession | None:
        session = self._sessions.get(session_id)
        if not session:
            return None
        now = time.monotonic()
        if now - session.last_used_at > self._ttl:
            self._sessions.pop(session_id, None)
            return None
        session.last_used_at = now
        return session

    def verify_stream_token(self, session_id: str, token: str) -> bool:
        session = self.get(session_id)
        if not session or not token:
            return False
        return hmac.compare_digest(session.stream_token_digest, self._digest(token))

    def delete(self, session_id: str) -> bool:
        return self._sessions.pop(session_id, None) is not None


def parse_friend_invite_url(raw_url: str) -> dict[str, str]:
    """Validate and decompose an HTTP/HTTPS friend invite link."""
    text = str(raw_url or "").strip()
    if not text or len(text) > MAX_INVITE_URL_CHARS:
        raise ValueError("guest_relay_invalid_url")
    if any(ord(ch) < 32 or ord(ch) == 127 for ch in text):
        raise ValueError("guest_relay_invalid_url")
    parsed = urlsplit(text)
    if parsed.scheme.lower() not in {"http", "https"} or not parsed.netloc:
        raise ValueError("guest_relay_invalid_url")
    if parsed.username or parsed.password:
        raise ValueError("guest_relay_invalid_url")

    fragment = parsed.fragment or ""
    if "?" in fragment:
        frag_path, frag_query = fragment.split("?", 1)
    else:
        frag_path, frag_query = fragment, ""
    params = parse_qs(frag_query, keep_blank_values=False)
    if frag_path not in {"/join", "/play"}:
        raise ValueError("guest_relay_unsupported_link")
    if params.get("peer") == ["1"]:
        raise ValueError("guest_relay_unsupported_link")
    if frag_path == "/play" and params.get("share") != ["1"]:
        raise ValueError("guest_relay_unsupported_link")
    game_values = params.get("game") or []
    if len(game_values) != 1 or not game_values[0].strip() or len(game_values[0]) > 512:
        raise ValueError("guest_relay_missing_game")
    game_key = game_values[0].strip()

    # Optional explicit backend override embedded in standalone share links (`server=`).
    server_override = (params.get("server") or [""])[0].strip()
    if server_override:
        srv = urlsplit(server_override)
        if srv.scheme.lower() not in {"http", "https"} or not srv.netloc or srv.username or srv.password:
            raise ValueError("guest_relay_invalid_url")
        remote_origin = f"{srv.scheme.lower()}://{srv.netloc}"
        base_path = srv.path.rstrip("/")
        remote_base = f"{remote_origin}{base_path}"
    else:
        remote_origin = f"{parsed.scheme.lower()}://{parsed.netloc}"
        base_path = parsed.path.rstrip("/")
        if base_path.endswith("/index.html"):
            base_path = base_path[: -len("/index.html")]
        remote_base = f"{remote_origin}{base_path}"

    seat_token = (params.get("seat") or params.get("token") or [""])[0].strip()
    return {
        "remote_base": remote_base,
        "remote_origin": remote_origin,
        "game_key": game_key,
        "seat_token": seat_token,
        "route_path": frag_path,
    }


def is_allowed_relay_path(game_key: str, method: str, tail: str) -> bool:
    """Only allow requests scoped to the invited game or read-only rule/health discovery."""
    normalized = "/" + tail.lstrip("/")
    if ".." in normalized.split("/") or "/guest-relay/" in normalized:
        return False
    encoded_key = quote(game_key, safe="")
    raw_prefix = f"/api/games/{game_key}"
    enc_prefix = f"/api/games/{encoded_key}"
    if (
        normalized in {raw_prefix, enc_prefix}
        or normalized.startswith(f"{raw_prefix}/")
        or normalized.startswith(f"{enc_prefix}/")
    ):
        parts = [part for part in normalized.split("/") if part]
        if len(parts) >= 3 and unquote(parts[2]) == game_key:
            return True
        return False
    if method.upper() == "GET" and (
        normalized == "/api/health"
        or normalized == "/api/rules"
        or normalized.startswith("/api/rules/")
    ):
        return True
    return False
