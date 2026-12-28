"""Subprocess manager for the local Kokoro TTS worker."""

from __future__ import annotations

import asyncio
import atexit
from collections import deque
import os
import secrets
import socket
import subprocess
import sys
import threading
import weakref
from typing import Any

import aiohttp

from src.localization.messages import t as _t
from .local_models import (
    ESPEAK_FILES,
    LocalKokoroModelManager,
    LocalTtsModelError,
    MODEL_ID,
    REQUIRED_FILES,
    parse_kokoro_speaker_id,
)


def _find_free_loopback_port() -> int:
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as sock:
        sock.bind(("127.0.0.1", 0))
        return int(sock.getsockname()[1])


def _stop_weak_service(ref: "weakref.ReferenceType[LocalKokoroService]") -> None:
    svc = ref()
    if svc is not None:
        svc.stop_sync()


class LocalKokoroService:
    """Lazy-starting loopback subprocess client for local Kokoro synthesis."""

    def __init__(self, manager: LocalKokoroModelManager) -> None:
        self.manager = manager
        self._proc: subprocess.Popen[Any] | None = None
        self._port: int = 0
        self._worker_token: str = ""
        self._runtime_generation: str = ""
        self._stderr_tail: deque[str] = deque(maxlen=40)
        self._lock = asyncio.Lock()
        atexit.register(_stop_weak_service, weakref.ref(self))

    def runtime_generation(self) -> str:
        """Generation of the runtime the live worker was spawned with (empty when idle)."""

        if self._proc is None or self._proc.poll() is not None:
            return ""
        return self._runtime_generation

    @staticmethod
    def _drain_stderr(stream: Any, tail: deque[str]) -> None:
        try:
            for raw_line in iter(stream.readline, b""):
                if not raw_line:
                    break
                text = raw_line.decode("utf-8", errors="replace").strip()
                if text:
                    tail.append(text[-200:])
        except OSError:
            pass
        finally:
            try:
                stream.close()
            except OSError:
                pass

    async def ensure_running(self, *, timeout_seconds: float = 45.0) -> tuple[str, str]:
        async with self._lock:
            if self._proc is not None and self._proc.poll() is None and self._port > 0:
                if await self._check_health(self._port):
                    return f"http://127.0.0.1:{self._port}", self._worker_token
            status = self.manager.verify_installed(MODEL_ID)
            # A failed integrity check must block loading the corrupt file even
            # before the optional runtime is inspected.
            if not status["installed"]:
                broken = [
                    *status["hash_mismatch"],
                    *status["size_mismatch"],
                    *status["empty"],
                ]
                all_wanted = len(REQUIRED_FILES) + len(ESPEAK_FILES)
                never_downloaded = (
                    not broken
                    and len(status["missing"]) == all_wanted
                    and status["metadata_state"] == "missing"
                )
                if never_downloaded:
                    raise LocalTtsModelError(_t("tts.service.local_model_not_downloaded"))
                detail_files = ", ".join(dict.fromkeys((*broken, *status["missing"])))
                raise LocalTtsModelError(
                    _t("tts.service.local_model_integrity_failed", files=detail_files or status["model_id"])
                )
            if not status["runtime_available"]:
                if status.get("runtime_installable"):
                    raise LocalTtsModelError(
                        _t("tts.service.local_runtime_install_advice_oneclick", detail=status["runtime_detail"])
                    )
                raise LocalTtsModelError(
                    _t("tts.service.local_runtime_install_advice", detail=status["runtime_detail"], hint=status["runtime_install_hint"])
                )

            self.stop_sync()
            port = _find_free_loopback_port()
            worker_token = secrets.token_hex(24)
            model_dir = self.manager.model_dir(MODEL_ID)
            # The runtime directory is injected at sys.path[0] by the bootstrap:
            # the portable embedded Python ignores PYTHONPATH, and the Docker
            # managed site-packages is replaced on every update.
            cmd = self.manager.runtime.worker_command(model_dir, host="127.0.0.1", port=port)
            generation = self.manager.runtime_generation()
            env = {**os.environ, "DICEFRAME_TTS_WORKER_TOKEN": worker_token}
            popen_kwargs: dict[str, Any] = {
                "stdout": subprocess.DEVNULL,
                "stderr": subprocess.PIPE,
                "env": env,
            }
            if os.name == "nt":
                popen_kwargs["creationflags"] = getattr(subprocess, "CREATE_NO_WINDOW", 0)
            self._stderr_tail.clear()
            self._proc = subprocess.Popen(cmd, **popen_kwargs)
            if self._proc.stderr is not None:
                threading.Thread(
                    target=self._drain_stderr,
                    args=(self._proc.stderr, self._stderr_tail),
                    daemon=True,
                ).start()
            self._port = port
            self._worker_token = worker_token
            self._runtime_generation = generation
            deadline = asyncio.get_running_loop().time() + timeout_seconds
            while asyncio.get_running_loop().time() < deadline:
                if self._proc.poll() is not None:
                    stderr = "\n".join(self._stderr_tail).strip()[-400:]
                    self.stop_sync()
                    raise LocalTtsModelError(_t("tts.service.local_worker_failed", detail=stderr or _t("tts.service.local_worker_exited")))
                if await self._check_health(port):
                    return f"http://127.0.0.1:{port}", worker_token
                await asyncio.sleep(0.25)
            self.stop_sync()
            raise LocalTtsModelError(_t("tts.service.local_worker_timeout"))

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
        base_url, worker_token = await self.ensure_running()
        sid = parse_kokoro_speaker_id(voice)
        timeout = aiohttp.ClientTimeout(total=max(10.0, float(timeout_seconds)))
        headers = {"X-Worker-Token": worker_token} if worker_token else {}
        try:
            async with aiohttp.ClientSession(timeout=timeout) as session:
                async with session.post(
                    f"{base_url}/synthesize",
                    json={"text": text, "sid": sid, "speed": max(0.5, min(float(speed), 2.0))},
                    headers=headers,
                ) as resp:
                    if resp.status >= 400:
                        detail = (await resp.text())[:500]
                        raise LocalTtsModelError(_t("tts.service.local_synth_failed", status=resp.status, detail=detail))
                    body = await resp.read()
                    if not body:
                        raise LocalTtsModelError(_t("tts.service.local_empty_audio"))
                    return body, "audio/wav"
        except LocalTtsModelError:
            raise
        except (aiohttp.ClientError, TimeoutError, OSError) as exc:
            # 仅在持锁确认 worker 已退出或健康检查失败时才清理，不误杀正在服务其他请求的存活进程。
            async with self._lock:
                if self._proc is not None and (
                    self._proc.poll() is not None
                    or self._port <= 0
                    or not await self._check_health(self._port)
                ):
                    self.stop_sync()
            raise LocalTtsModelError(_t("tts.service.local_connect_failed", detail=str(exc))) from exc

    def stop_sync(self) -> None:
        proc = self._proc
        self._proc = None
        self._port = 0
        self._worker_token = ""
        self._runtime_generation = ""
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
