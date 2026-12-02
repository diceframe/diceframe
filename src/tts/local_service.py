"""Subprocess manager for the local Kokoro TTS worker."""

from __future__ import annotations

import asyncio
import socket
import subprocess
import sys
from pathlib import Path
from typing import Any

import aiohttp

from src.localization.messages import t as _t
from .local_models import (
    LocalKokoroModelManager,
    LocalTtsModelError,
    MODEL_ID,
    parse_kokoro_speaker_id,
)


def _find_free_loopback_port() -> int:
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as sock:
        sock.bind(("127.0.0.1", 0))
        return int(sock.getsockname()[1])


class LocalKokoroService:
    """Lazy-starting loopback subprocess client for local Kokoro synthesis."""

    def __init__(self, manager: LocalKokoroModelManager) -> None:
        self.manager = manager
        self._proc: subprocess.Popen[Any] | None = None
        self._port: int = 0
        self._lock = asyncio.Lock()

    async def ensure_running(self, *, timeout_seconds: float = 45.0) -> str:
        async with self._lock:
            if self._proc is not None and self._proc.poll() is None and self._port > 0:
                if await self._check_health(self._port):
                    return f"http://127.0.0.1:{self._port}"
            status = self.manager.verify_installed(MODEL_ID)
            if not status["runtime_available"]:
                raise LocalTtsModelError(
                    _t("tts.messages.local_runtime_install_advice", detail=status["runtime_detail"], hint=status["runtime_install_hint"])
                )
            if not status["installed"]:
                raise LocalTtsModelError(_t("tts.messages.local_model_not_downloaded"))

            self.stop_sync()
            port = _find_free_loopback_port()
            model_dir = self.manager.model_dir(MODEL_ID)
            cmd = [
                sys.executable,
                "-m",
                "src.tts.local_worker",
                "--model-dir",
                str(model_dir),
                "--host",
                "127.0.0.1",
                "--port",
                str(port),
            ]
            self._proc = subprocess.Popen(
                cmd,
                stdout=subprocess.DEVNULL,
                stderr=subprocess.PIPE,
            )
            self._port = port
            deadline = asyncio.get_running_loop().time() + timeout_seconds
            while asyncio.get_running_loop().time() < deadline:
                if self._proc.poll() is not None:
                    stderr = ""
                    if self._proc.stderr is not None:
                        try:
                            stderr = self._proc.stderr.read().decode("utf-8", errors="replace").strip()[-400:]
                        except OSError:
                            stderr = ""
                    self.stop_sync()
                    raise LocalTtsModelError(_t("tts.messages.local_worker_failed", detail=stderr or _t("tts.messages.local_worker_exited")))
                if await self._check_health(port):
                    return f"http://127.0.0.1:{port}"
                await asyncio.sleep(0.25)
            self.stop_sync()
            raise LocalTtsModelError(_t("tts.messages.local_worker_timeout"))

    async def _check_health(self, port: int) -> bool:
        timeout = aiohttp.ClientTimeout(total=2.0)
        try:
            async with aiohttp.ClientSession(timeout=timeout) as session:
                async with session.get(f"http://127.0.0.1:{port}/health") as resp:
                    return resp.status == 200
        except (aiohttp.ClientError, TimeoutError, OSError):
            return False

    async def synthesize(
        self,
        text: str,
        *,
        voice: str = "",
        speed: float = 1.0,
        timeout_seconds: float = 60.0,
    ) -> tuple[bytes, str]:
        base_url = await self.ensure_running()
        sid = parse_kokoro_speaker_id(voice)
        timeout = aiohttp.ClientTimeout(total=max(10.0, float(timeout_seconds)))
        try:
            async with aiohttp.ClientSession(timeout=timeout) as session:
                async with session.post(
                    f"{base_url}/synthesize",
                    json={"text": text, "sid": sid, "speed": max(0.5, min(float(speed), 2.0))},
                ) as resp:
                    if resp.status >= 400:
                        detail = (await resp.text())[:500]
                        raise LocalTtsModelError(_t("tts.messages.local_synth_failed", status=resp.status, detail=detail))
                    body = await resp.read()
                    if not body:
                        raise LocalTtsModelError(_t("tts.messages.local_empty_audio"))
                    return body, "audio/wav"
        except LocalTtsModelError:
            raise
        except (aiohttp.ClientError, TimeoutError, OSError) as exc:
            self.stop_sync()
            raise LocalTtsModelError(_t("tts.messages.local_connect_failed", detail=str(exc))) from exc

    def stop_sync(self) -> None:
        proc = self._proc
        self._proc = None
        self._port = 0
        if proc is None:
            return
        try:
            if proc.poll() is None:
                proc.terminate()
                try:
                    proc.wait(timeout=3)
                except subprocess.TimeoutExpired:
                    proc.kill()
        except OSError:
            pass
