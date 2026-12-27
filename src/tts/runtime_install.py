"""Managed installation and probing of the optional ``sherpa-onnx`` TTS runtime.

Ownership
---------
This module owns everything about the *runtime* half of offline Kokoro TTS:

* the pinned, verified package version and the platforms that have wheels for it;
* a dedicated runtime environment under the DiceFrame data directory instead of
  mutating the interpreter that currently runs the API process;
* a single-flight asynchronous installer with staging, health probe, minimal
  inference probe and an atomic pointer switch;
* the availability probe used by the status endpoint and the TTS worker.

Why a dedicated environment
---------------------------
``importlib.util.find_spec`` only says "a module file is somewhere on this
interpreter's path". It says nothing about whether the native library loads, and
a ``pip install`` into the live environment is exactly what we must not do:

* system Python (source deployments on Windows/macOS) would be modified globally;
* the Docker image runs from a versioned ``_updater`` tree whose
  ``site-packages`` is replaced on every application update, so a package
  installed there silently disappears after an update;
* a portable package ships an embedded Python whose ``site-packages`` is a
  curated, hash-locked tree; adding an unpinned wheel to it breaks the
  packaging contract.

So the runtime is installed with ``pip --target <data>/runtime/tts/<version>``
into an isolated directory (no ``--upgrade``, no shared dependency resolution,
``--only-binary=:all:`` so a source build is impossible), probed with a fresh
interpreter, and published by atomically replacing a small ``current.json``
pointer. The TTS worker inserts that directory at the front of ``sys.path`` at
startup, which also works for the Windows embedded Python that ignores
``PYTHONPATH``.

Failure modes are explicit and fail closed: unsupported platform, read-only data
directory, wrong pinned version, failed import/API probe or failed inference all
leave the previously active runtime untouched and record a diagnosable
``install-state.json``. When ``pip`` is absent (e.g. Windows portable embedded
Python) or fails, the installer falls back to the pure-Python PEP 503/427
wheel installer in ``src.tts.wheel_installer`` using the same staging and probe
pipeline.
"""

from __future__ import annotations

import asyncio
import inspect
import json
import logging
import os
import platform
import re
import shutil
import subprocess
import sys
import time
import uuid
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Awaitable, Callable, Mapping, Sequence

from src.localization.messages import t as _t
from src.tts.wheel_installer import detect_interpreter_arch

logger = logging.getLogger("trpg")


RUNTIME_PACKAGE = "sherpa-onnx"
#: Last 1.x release: the Kokoro entry points used by ``src.tts.local_worker``
#: (``OfflineTtsKokoroModelConfig`` + ``OfflineTts``) are verified against it.
#: Wheels exist for CPython 3.10-3.13 on Windows/macOS/Linux (glibc, not musl).
PINNED_RUNTIME_VERSION = "1.13.8"
#: Exactly one top-level package plus its native core, both pinned. The core wheel
#: is ``py3-none-<platform>`` and declares no third-party dependencies, so the
#: target directory cannot shadow or downgrade anything the app already uses.
PINNED_RUNTIME_REQUIREMENTS: tuple[str, ...] = (
    f"{RUNTIME_PACKAGE}=={PINNED_RUNTIME_VERSION}",
    f"sherpa-onnx-core=={PINNED_RUNTIME_VERSION}",
)
PINNED_RUNTIME_PACKAGES: tuple[str, ...] = (RUNTIME_PACKAGE, "sherpa-onnx-core")

RUNTIME_DIR_PREFIX = "sherpa-onnx-"
POINTER_FILE = "current.json"
STATE_FILE = "install-state.json"
STAGING_PREFIX = ".staging-"
BACKUP_PREFIX = ".previous-"

DEFAULT_INSTALL_TIMEOUT_SECONDS = 900.0
DEFAULT_PROBE_TIMEOUT_SECONDS = 120.0
DEFAULT_INFERENCE_TIMEOUT_SECONDS = 180.0
PIP_PROBE_TIMEOUT_SECONDS = 30.0
MIN_FREE_BYTES = 256 * 1024 * 1024
MAX_DETAIL_CHARS = 600

STATE_MISSING = "missing"
STATE_READY = "ready"
STATE_UNUSABLE = "unusable"
STATE_RESTART_REQUIRED = "restart_required"
STATE_INSTALLING = "installing"
STATE_FAILED = "failed"

#: CPython minor versions that have a verified ``sherpa-onnx`` wheel for the
#: pinned release. Anything else must not be installed automatically.
SUPPORTED_PYTHON_MINORS = (10, 11, 12, 13)
MIN_GLIBC = (2, 17)
MIN_GLIBC_ARMV7 = (2, 35)

#: Runs inside a fresh interpreter with the *same* executable and environment the
#: TTS worker uses, so "importable" means "the worker can import and use it".
_PROBE_SOURCE = r"""
import json, os, sys

runtime_dir = sys.argv[1]
model_dir = sys.argv[2]
if runtime_dir:
    sys.path.insert(0, runtime_dir)
result = {"ok": False, "stage": "import", "version": "", "error": "", "sample_rate": 0}
try:
    import sherpa_onnx
except BaseException as exc:  # noqa: BLE001 - any failure is a probe result
    result["error"] = "%s: %s" % (type(exc).__name__, exc)
    print(json.dumps(result))
    raise SystemExit(0)
result["version"] = str(getattr(sherpa_onnx, "__version__", "") or "")
required = ("OfflineTts", "OfflineTtsConfig", "OfflineTtsModelConfig", "OfflineTtsKokoroModelConfig")
missing = [name for name in required if not hasattr(sherpa_onnx, name)]
result["stage"] = "api"
if missing:
    result["error"] = "missing: " + ",".join(missing)
    print(json.dumps(result))
    raise SystemExit(0)
if model_dir and os.path.isdir(model_dir):
    result["stage"] = "inference"
    try:
        config = sherpa_onnx.OfflineTtsConfig(
            model=sherpa_onnx.OfflineTtsModelConfig(
                kokoro=sherpa_onnx.OfflineTtsKokoroModelConfig(
                    model=os.path.join(model_dir, "model.int8.onnx"),
                    voices=os.path.join(model_dir, "voices.bin"),
                    tokens=os.path.join(model_dir, "tokens.txt"),
                    data_dir=os.path.join(model_dir, "espeak-ng-data"),
                    lexicon="%s,%s" % (
                        os.path.join(model_dir, "lexicon-us-en.txt"),
                        os.path.join(model_dir, "lexicon-zh.txt"),
                    ),
                ),
                provider="cpu",
                debug=False,
                num_threads=1,
            ),
            max_num_sentences=1,
        )
        tts = sherpa_onnx.OfflineTts(config)
        audio = tts.generate("hello", sid=57, speed=1.0)
        samples = getattr(audio, "samples", None) or []
        result["sample_rate"] = int(getattr(audio, "sample_rate", 0) or 0)
        if not samples:
            result["error"] = "empty audio"
            print(json.dumps(result))
            raise SystemExit(0)
    except BaseException as exc:  # noqa: BLE001
        result["error"] = "%s: %s" % (type(exc).__name__, exc)
        print(json.dumps(result))
        raise SystemExit(0)
result["ok"] = True
result["stage"] = "ok"
print(json.dumps(result))
"""

#: Worker bootstrap. The embedded portable Python ignores ``PYTHONPATH`` (its
#: ``._pth`` pins ``sys.path``), so the runtime directory is injected in-process
#: instead of relying on the environment.
_WORKER_BOOTSTRAP = r"""
import runpy, sys

runtime = sys.argv.pop(1)
if runtime:
    sys.path.insert(0, runtime)
sys.argv[0] = "src.tts.local_worker"
runpy.run_module("src.tts.local_worker", run_name="__main__")
"""


class LocalTtsRuntimeError(RuntimeError):
    """Raised when the optional TTS runtime cannot be installed or probed."""


@dataclass(frozen=True)
class PlatformSupport:
    supported: bool
    label: str
    reason: str = ""


@dataclass(frozen=True)
class ProbeOutcome:
    ok: bool
    stage: str
    version: str = ""
    error: str = ""
    sample_rate: int = 0


@dataclass(frozen=True)
class InstallPlan:
    """Everything the installer needs to run one attempt."""

    command: tuple[str, ...]
    staging_dir: Path
    version: str
    timeout: float


@dataclass(frozen=True)
class RuntimeStatus:
    state: str
    available: bool
    detail: str
    install_hint: str
    version: str = ""
    origin: str = ""
    installable: bool = False
    error: str = ""
    installing: bool = False


def runtime_root(models_dir: Path) -> Path:
    """``<data>/runtime/tts`` for a ``<data>/models/tts`` model directory."""

    return (Path(models_dir).resolve().parent.parent / "runtime" / "tts").resolve()


def _glibc_version() -> tuple[int, int] | None:
    try:
        name, release = platform.libc_ver()
    except (OSError, ValueError):  # pragma: no cover - platform dependent
        return None
    if str(name).lower() != "glibc":
        return None
    parts = re.findall(r"\d+", str(release or ""))
    if len(parts) < 2:
        return None
    return (int(parts[0]), int(parts[1]))


def platform_support(
    *,
    platform_name: str | None = None,
    machine: str | None = None,
    python_version: tuple[int, int] | None = None,
    glibc: tuple[int, int] | None = None,
    implemented_by: str = "cpython",
) -> PlatformSupport:
    """Decide whether a verified wheel exists for this interpreter/platform."""

    name = (platform_name or sys.platform).lower()
    arch = detect_interpreter_arch(name, machine)
    version = python_version or tuple(sys.version_info[:2])  # type: ignore[assignment]
    label = f"{name}-{arch}-cp{version[0]}{version[1]}"
    if implemented_by != "cpython":
        return PlatformSupport(False, label, "cpython-only")
    if version[1] not in SUPPORTED_PYTHON_MINORS:
        return PlatformSupport(False, label, "python-minor")
    if name == "win32":
        return PlatformSupport(arch in {"amd64", "x86_64", "arm64", "x86", "i386"}, label, "windows-arch")
    if name == "darwin":
        return PlatformSupport(arch in {"x86_64", "arm64"}, label, "macos-arch")
    if name.startswith("linux"):
        if arch not in {"x86_64", "amd64", "aarch64", "arm64", "armv7l"}:
            return PlatformSupport(False, label, "linux-arch")
        libc = glibc if glibc is not None else _glibc_version()
        if libc is None:
            # musl (Alpine) has no manylinux wheel at all.
            return PlatformSupport(False, label, "libc")
        minimum = MIN_GLIBC_ARMV7 if arch == "armv7l" else MIN_GLIBC
        return PlatformSupport(tuple(libc) >= minimum, label, "glibc")
    return PlatformSupport(False, label, "platform")


def install_hint(version: str = PINNED_RUNTIME_VERSION) -> str:
    return f"pip install {RUNTIME_PACKAGE}=={version}"


def environment_runtime_present() -> bool:
    """Cheap "a file named sherpa_onnx exists on this interpreter's path" check.

    Never used as the availability answer on its own: it only decides whether a
    real probe (import + API surface + inference when the model is ready) is worth
    running. A ``find_spec`` hit with a broken shared library still counts as
    unavailable.
    """

    import importlib.util

    return importlib.util.find_spec("sherpa_onnx") is not None


def pip_available() -> bool:
    """Cheap check used to prefer ``pip --target`` before falling back to direct wheel install."""
    import importlib.util

    try:
        return importlib.util.find_spec("pip") is not None
    except (ImportError, ValueError):
        return False


_REDACT_PATTERN = re.compile(r"(?P<scheme>[a-z][a-z0-9+.-]*://)[^/\s:@]+:[^/\s@]+@", re.IGNORECASE)


def redact_secrets(text: str, limit: int = MAX_DETAIL_CHARS) -> str:
    """Keep diagnostics, drop inline credentials (proxy/index URLs)."""

    cleaned = _REDACT_PATTERN.sub(r"\g<scheme>***@", str(text or ""))
    return cleaned.strip()[-limit:]


def _tail(lines: Sequence[str], count: int = 20) -> str:
    return "\n".join(str(line) for line in list(lines)[-count:])


class LocalTtsRuntimeOwner:
    """Single-flight owner of the managed TTS runtime directory."""

    def __init__(
        self,
        root: Path,
        *,
        python: str | None = None,
        environ: Mapping[str, str] | None = None,
        plan_builder: Callable[[Path, str], InstallPlan | Awaitable[InstallPlan]] | None = None,
        probe_fn: Callable[[Path | None, Path | None, float], ProbeOutcome] | None = None,
        proxy_url: str | None = None,
        install_timeout: float = DEFAULT_INSTALL_TIMEOUT_SECONDS,
        probe_timeout: float = DEFAULT_PROBE_TIMEOUT_SECONDS,
        inference_timeout: float = DEFAULT_INFERENCE_TIMEOUT_SECONDS,
    ) -> None:
        self.root = Path(root).resolve()
        self.python = python or sys.executable
        self.environ: Mapping[str, str] = dict(environ if environ is not None else os.environ)
        self.proxy_url: str | None = str(proxy_url or "").strip() or None
        self.install_timeout = float(install_timeout)
        self.probe_timeout = float(probe_timeout)
        self.inference_timeout = float(inference_timeout)
        self._plan_builder = plan_builder
        self._probe_fn = probe_fn
        self._task: asyncio.Task[dict[str, Any]] | None = None
        self._start_lock: asyncio.Lock | None = None
        self._loop: asyncio.AbstractEventLoop | None = None
        self._proc: asyncio.subprocess.Process | None = None
        self._probe_cache: dict[str, RuntimeStatus] = {}
        self._installing = False
        self._last_error = ""

    # ------------------------------------------------------------------ layout

    @property
    def pointer_path(self) -> Path:
        return self.root / POINTER_FILE

    @property
    def state_path(self) -> Path:
        return self.root / STATE_FILE

    def version_dir(self, version: str = PINNED_RUNTIME_VERSION) -> Path:
        return self.root / f"{RUNTIME_DIR_PREFIX}{version}"

    def _read_json(self, path: Path) -> dict[str, Any]:
        try:
            data = json.loads(path.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            return {}
        return data if isinstance(data, dict) else {}

    def _write_json_atomic(self, path: Path, payload: dict[str, Any]) -> None:
        path.parent.mkdir(parents=True, exist_ok=True)
        temporary = path.with_name(f"{path.name}.{uuid.uuid4().hex[:8]}.tmp")
        temporary.write_text(json.dumps(payload, ensure_ascii=False, indent=2), encoding="utf-8")
        os.replace(temporary, path)

    def read_pointer(self) -> dict[str, Any]:
        return self._read_json(self.pointer_path)

    def read_install_state(self) -> dict[str, Any]:
        return self._read_json(self.state_path)

    def active_dir(self) -> Path | None:
        """Published runtime directory, only when it is inside our own root."""

        pointer = self.read_pointer()
        raw = str(pointer.get("path") or "").strip()
        version = str(pointer.get("version") or "").strip()
        if not raw or not version:
            return None
        candidate = (self.root / raw).resolve()
        try:
            candidate.relative_to(self.root)
        except ValueError:
            return None
        return candidate if (candidate / "sherpa_onnx").is_dir() else None

    def runtime_python_path(self) -> Path | None:
        return self.active_dir()

    def active_version(self) -> str:
        return str(self.read_pointer().get("version") or "") if self.active_dir() else ""

    def generation(self) -> str:
        """Identity of the currently published runtime (empty when none)."""

        directory = self.active_dir()
        if directory is None:
            return ""
        try:
            mtime = self.pointer_path.stat().st_mtime_ns
        except OSError:
            mtime = -1
        return f"{directory.name}:{mtime}"

    @property
    def installing(self) -> bool:
        return self._installing

    def worker_command(
        self,
        model_dir: Path,
        *,
        host: str,
        port: int,
    ) -> list[str]:
        """Worker argv with the published runtime injected at ``sys.path[0]``."""

        runtime_dir = self.runtime_python_path()
        return [
            self.python,
            "-B",
            "-c",
            _WORKER_BOOTSTRAP,
            str(runtime_dir) if runtime_dir is not None else "",
            "--model-dir",
            str(model_dir),
            "--host",
            host,
            "--port",
            str(port),
        ]

    # ------------------------------------------------------------------ probe

    def _run_probe(self, runtime_dir: Path | None, model_dir: Path | None, timeout: float) -> ProbeOutcome:
        if self._probe_fn is not None:
            return self._probe_fn(runtime_dir, model_dir, timeout)
        command = [
            self.python,
            "-B",
            "-c",
            _PROBE_SOURCE,
            str(runtime_dir) if runtime_dir is not None else "",
            str(model_dir) if model_dir is not None else "",
        ]
        try:
            completed = subprocess.run(
                command,
                capture_output=True,
                text=True,
                timeout=max(5.0, float(timeout)),
                env=dict(self.environ),
                cwd=str(self.root) if self.root.is_dir() else None,
            )
        except subprocess.TimeoutExpired:
            return ProbeOutcome(False, "timeout", error="probe timed out")
        except OSError as exc:
            return ProbeOutcome(False, "spawn", error=f"{type(exc).__name__}: {exc}")
        payload: Any = None
        for line in reversed((completed.stdout or "").splitlines()):
            line = line.strip()
            if line.startswith("{"):
                try:
                    payload = json.loads(line)
                except ValueError:
                    payload = None
                if isinstance(payload, dict):
                    break
        if not isinstance(payload, dict):
            detail = redact_secrets((completed.stderr or "") or (completed.stdout or ""))
            return ProbeOutcome(False, "output", error=detail or f"exit {completed.returncode}")
        return ProbeOutcome(
            ok=bool(payload.get("ok")),
            stage=str(payload.get("stage") or ""),
            version=str(payload.get("version") or ""),
            error=redact_secrets(str(payload.get("error") or "")),
            sample_rate=int(payload.get("sample_rate") or 0),
        )

    def _status_from_probe(
        self,
        outcome: ProbeOutcome,
        *,
        origin: str,
        version: str,
        worker_generation: str,
        generation: str,
    ) -> RuntimeStatus:
        if not outcome.ok:
            detail = outcome.error or outcome.stage
            return RuntimeStatus(
                state=STATE_UNUSABLE,
                available=False,
                detail=_t("tts.service.local_runtime_unusable", stage=outcome.stage or "probe", detail=detail),
                install_hint=install_hint(version or PINNED_RUNTIME_VERSION),
                version=version or outcome.version,
                origin=origin,
                installable=self._installable(),
                error=detail,
            )
        effective = outcome.version or version
        if worker_generation and generation and worker_generation != generation:
            return RuntimeStatus(
                state=STATE_RESTART_REQUIRED,
                available=True,
                detail=_t("tts.service.local_runtime_restart_required", version=effective),
                install_hint=install_hint(effective or PINNED_RUNTIME_VERSION),
                version=effective,
                origin=origin,
                installable=self._installable(),
            )
        return RuntimeStatus(
            state=STATE_READY,
            available=True,
            detail=_t("tts.service.local_runtime_ready_version", version=effective or "?"),
            install_hint=install_hint(effective or PINNED_RUNTIME_VERSION),
            version=effective,
            origin=origin,
            installable=self._installable(),
        )

    def _installable(self) -> bool:
        return platform_support().supported

    def status(
        self,
        *,
        model_dir: Path | None = None,
        worker_generation: str = "",
        probe_inference: bool = False,
    ) -> RuntimeStatus:
        """Availability of the runtime for a freshly spawned TTS worker.

        ``find_spec`` is not availability: when a candidate runtime exists it is
        probed once per generation in a fresh interpreter and the verdict is
        cached. Nothing is probed while no candidate exists, so status polling on
        a box without the runtime stays free of subprocesses.
        """

        if self._installing:
            return RuntimeStatus(
                state=STATE_INSTALLING,
                available=False,
                detail=_t("tts.service.local_runtime_installing"),
                install_hint=install_hint(),
                version=PINNED_RUNTIME_VERSION,
                origin="managed",
                installable=False,
                installing=True,
            )

        directory = self.active_dir()
        generation = self.generation()
        if directory is not None:
            version = self.active_version()
            cached = self._probe_cache.get(generation)
            if cached is not None:
                if worker_generation and worker_generation != generation and cached.available:
                    return self._status_from_probe(
                        ProbeOutcome(True, "ok", version=version),
                        origin=cached.origin,
                        version=version,
                        worker_generation=worker_generation,
                        generation=generation,
                    )
                return cached
            outcome = self._run_probe(
                directory,
                model_dir if probe_inference else None,
                self.inference_timeout if probe_inference else self.probe_timeout,
            )
            status = self._status_from_probe(
                outcome,
                origin="managed",
                version=version,
                worker_generation=worker_generation,
                generation=generation,
            )
            if status.state == STATE_READY:
                self._probe_cache[generation] = status
            return status

        # No managed runtime: a package installed in the interpreter's own
        # environment can still be usable (manual/pip-into-venv deployments).
        if environment_runtime_present():
            marker = f"environment::{self.python}::{sys.version_info[:3]}"
            cached = self._probe_cache.get(marker)
            if cached is not None:
                return cached
            outcome = self._run_probe(
                None,
                model_dir if probe_inference else None,
                self.inference_timeout if probe_inference else self.probe_timeout,
            )
            status = self._status_from_probe(
                outcome,
                origin="environment",
                version=PINNED_RUNTIME_VERSION,
                worker_generation=worker_generation,
                generation="",
            )
            if status.state == STATE_READY:
                self._probe_cache[marker] = status
            return status

        state = self.read_install_state()
        failed = str(state.get("status") or "") == STATE_FAILED
        support = platform_support()
        installable = support.supported
        if not support.supported:
            detail = _t("tts.service.local_runtime_platform_unsupported", platform=support.label)
        else:
            detail = _t("tts.service.local_runtime_missing")
        return RuntimeStatus(
            state=STATE_FAILED if failed else STATE_MISSING,
            available=False,
            detail=detail,
            install_hint=install_hint(),
            version=PINNED_RUNTIME_VERSION,
            origin="",
            installable=installable,
            error=redact_secrets(str(state.get("error") or self._last_error or "")) if failed else "",
        )

    def invalidate(self) -> None:
        self._probe_cache.clear()

    # ---------------------------------------------------------------- install

    def _get_start_lock(self) -> asyncio.Lock:
        if self._start_lock is None:
            self._start_lock = asyncio.Lock()
        return self._start_lock

    async def install(
        self,
        *,
        model_dir: Path | None = None,
        timeout: float | None = None,
    ) -> dict[str, Any]:
        """Install (or reuse) the pinned runtime. Concurrent callers share one run.

        The installer runs in its own task: an HTTP client that disconnects and
        cancels its wait can never cancel or duplicate the installation, and the
        next caller attaches to the same task instead of starting a second pip.
        """

        async with self._get_start_lock():
            self._loop = asyncio.get_running_loop()
            task = self._task
            if task is None or task.done():
                task = asyncio.create_task(
                    self._run_install(model_dir=model_dir, timeout=timeout),
                    name="diceframe-tts-runtime-install",
                )
                task.add_done_callback(_consume_task_result)
                self._task = task
        return await asyncio.shield(task)

    async def _run_install(self, *, model_dir: Path | None, timeout: float | None) -> dict[str, Any]:
        started_at = time.time()
        self._installing = True
        self._last_error = ""
        staging: Path | None = None
        try:
            support = platform_support()
            if not support.supported:
                raise LocalTtsRuntimeError(
                    _t("tts.service.local_runtime_platform_unsupported", platform=support.label)
                )
            self._ensure_writable_root()
            self._cleanup_staging()
            effective_timeout = timeout or self.install_timeout
            if self._plan_builder is not None:
                resolved = self._plan_builder(self.root, PINNED_RUNTIME_VERSION)
                plan = await resolved if inspect.isawaitable(resolved) else resolved
                staging = plan.staging_dir
                self._prepare_staging_dir(staging)
                self._write_install_started(plan.version, support.label, [redact_secrets(p) for p in plan.command], started_at)
                await self._spawn_and_wait(plan, timeout=effective_timeout)
                installed_version = plan.version
            else:
                installed_version = PINNED_RUNTIME_VERSION
                deadline = time.monotonic() + max(5.0, float(effective_timeout))
                use_pip = pip_available()
                pip_ok = False
                if use_pip:
                    try:
                        # Building the default plan runs ``python -m pip --version``,
                        # which must not stall the aiohttp loop while it answers.
                        plan = await asyncio.to_thread(self._build_pip_plan)
                        staging = plan.staging_dir
                        self._prepare_staging_dir(staging)
                        self._write_install_started(plan.version, support.label, [redact_secrets(p) for p in plan.command], started_at)
                        await self._spawn_and_wait(plan, timeout=max(1.0, deadline - time.monotonic()))
                        installed_version = plan.version
                        pip_ok = True
                    except asyncio.CancelledError:
                        raise
                    except LocalTtsRuntimeError as pip_exc:
                        # Fall back seamlessly to pure-Python direct wheel installer when pip is
                        # unavailable, broken, or blocked on default PyPI, within the remaining timeout budget.
                        logger.warning(
                            "pip runtime install failed, evaluating direct-wheel fallback: %s",
                            redact_secrets(str(pip_exc)),
                        )
                        if staging is not None:
                            shutil.rmtree(staging, ignore_errors=True)
                            staging = None
                        remaining = deadline - time.monotonic()
                        if remaining < 10.0:
                            raise
                if not pip_ok:
                    remaining = max(5.0, deadline - time.monotonic())
                    staging = self.root / f"{STAGING_PREFIX}{uuid.uuid4().hex[:8]}"
                    self._prepare_staging_dir(staging)
                    self._write_install_started(installed_version, support.label, ["direct-wheel"], started_at)
                    await self._install_via_direct_wheels(staging, installed_version, timeout=remaining)

            self._verify_pinned_packages(staging, installed_version)
            self._write_install_phase("probe")
            outcome = await asyncio.to_thread(self._run_probe, staging, None, self.probe_timeout)
            if not outcome.ok:
                raise LocalTtsRuntimeError(
                    _t(
                        "tts.service.local_runtime_probe_failed",
                        stage=outcome.stage or "probe",
                        detail=outcome.error or "unknown",
                    )
                )
            if model_dir is not None and model_dir.is_dir():
                self._write_install_phase("inference")
                inference = await asyncio.to_thread(
                    self._run_probe, staging, model_dir, self.inference_timeout
                )
                if not inference.ok:
                    raise LocalTtsRuntimeError(
                        _t(
                            "tts.service.local_runtime_inference_failed",
                            stage=inference.stage or "inference",
                            detail=inference.error or "unknown",
                        )
                    )
            self._write_install_phase("switch")
            target = self._publish(staging, installed_version)
            staging = None
            self.invalidate()
            generation = self.generation()
            status = self._status_from_probe(
                ProbeOutcome(True, "ok", version=outcome.version or installed_version),
                origin="managed",
                version=installed_version,
                worker_generation="",
                generation=generation,
            )
            self._probe_cache[generation] = status
            self._write_json_atomic(
                self.state_path,
                {
                    "schema": 1,
                    "status": STATE_READY,
                    "version": installed_version,
                    "phase": "ready",
                    "started_at": _utc_now(started_at),
                    "finished_at": _utc_now(),
                    "platform": support.label,
                    "path": target.name,
                    "probe_version": outcome.version or installed_version,
                    "sample_rate": outcome.sample_rate,
                },
            )
            return {
                "ok": True,
                "runtime_state": status.state,
                "runtime_available": status.available,
                "runtime_detail": status.detail,
                "runtime_version": status.version,
                "runtime_install_hint": status.install_hint,
                "runtime_origin": status.origin,
                "runtime_installable": status.installable,
                "runtime_error": "",
            }
        except asyncio.CancelledError:
            self._last_error = _t("tts.service.local_runtime_install_cancelled")
            self._write_failure_state(self._last_error, phase="cancelled")
            raise
        except Exception as exc:
            detail = redact_secrets(str(exc))
            self._last_error = detail
            self._write_failure_state(detail, phase=self._install_phase())
            raise LocalTtsRuntimeError(detail) from exc
        finally:
            self._installing = False
            self._proc = None
            if staging is not None:
                shutil.rmtree(staging, ignore_errors=True)

    def _prepare_staging_dir(self, staging: Path) -> None:
        if staging.exists():
            shutil.rmtree(staging, ignore_errors=True)
        staging.mkdir(parents=True, exist_ok=False)

    def _write_install_started(
        self, version: str, platform_label: str, command: list[str], started_at: float,
    ) -> None:
        self._write_json_atomic(
            self.state_path,
            {
                "schema": 1,
                "status": STATE_INSTALLING,
                "version": version,
                "phase": "install",
                "started_at": _utc_now(started_at),
                "platform": platform_label,
                "command": command,
            },
        )

    async def _install_via_direct_wheels(self, staging: Path, version: str, *, timeout: float) -> None:
        from src.tts.wheel_installer import install_wheels_direct

        try:
            await install_wheels_direct(
                staging,
                packages=PINNED_RUNTIME_PACKAGES,
                version=version,
                environ=self.environ,
                timeout=timeout,
                proxy_url=self.proxy_url,
            )
        except asyncio.TimeoutError as exc:
            raise LocalTtsRuntimeError(
                _t("tts.service.local_runtime_install_timeout", detail="wheel download timed out")
            ) from exc
        except asyncio.CancelledError:
            raise
        except Exception as exc:
            raise LocalTtsRuntimeError(
                _t("tts.service.local_runtime_install_failed", detail=redact_secrets(str(exc)))
            ) from exc

    async def _spawn_and_wait(self, plan: InstallPlan, *, timeout: float) -> None:
        try:
            self._proc = await asyncio.create_subprocess_exec(
                *plan.command,
                stdout=asyncio.subprocess.PIPE,
                stderr=asyncio.subprocess.PIPE,
                env=dict(self.environ),
                cwd=str(self.root),
            )
        except OSError as exc:
            raise LocalTtsRuntimeError(
                _t("tts.service.local_runtime_install_spawn_failed", detail=redact_secrets(str(exc)))
            ) from exc
        proc = self._proc
        state = self.read_install_state() or {}
        state.update({"installing_pid": proc.pid, "phase": "install"})
        try:
            self._write_json_atomic(self.state_path, state)
        except OSError:
            pass
        stdout_lines: list[str] = []
        stderr_lines: list[str] = []
        readers = [
            asyncio.create_task(_read_stream(proc.stdout, stdout_lines)),
            asyncio.create_task(_read_stream(proc.stderr, stderr_lines)),
        ]
        try:
            await asyncio.wait_for(proc.wait(), timeout=max(1.0, float(timeout)))
        except asyncio.CancelledError:
            await self._terminate(proc)
            for reader in readers:
                reader.cancel()
            await asyncio.gather(*readers, return_exceptions=True)
            raise
        except asyncio.TimeoutError as exc:
            await self._terminate(proc)
            await asyncio.gather(*readers, return_exceptions=True)
            detail = redact_secrets(_tail(stderr_lines) or _tail(stdout_lines))
            raise LocalTtsRuntimeError(
                _t("tts.service.local_runtime_install_timeout", detail=detail or _t("tts.service.local_runtime_install_killed"))
            ) from exc
        finally:
            if proc.returncode is not None:
                await asyncio.gather(*readers, return_exceptions=True)
        if proc.returncode != 0:
            detail = redact_secrets(_tail(stderr_lines) or _tail(stdout_lines))
            raise LocalTtsRuntimeError(
                _t("tts.service.local_runtime_install_failed", detail=detail or f"exit {proc.returncode}")
            )

    async def _terminate(self, proc: asyncio.subprocess.Process) -> None:
        if proc.returncode is not None:
            return
        try:
            proc.kill()
        except (ProcessLookupError, OSError):
            return
        try:
            await asyncio.wait_for(proc.wait(), timeout=10.0)
        except (asyncio.TimeoutError, ProcessLookupError, OSError):
            pass

    def _build_pip_plan(self) -> InstallPlan:
        self._ensure_pip_available()
        staging = self.root / f"{STAGING_PREFIX}{uuid.uuid4().hex[:8]}"
        # ``--target`` keeps every file inside our own directory: no shared
        # dependency is upgraded and the interpreter's site-packages is untouched.
        # ``--only-binary=:all:`` makes a missing wheel a hard failure instead of
        # a silent source build, and the versions are pinned exactly.
        command = (
            self.python,
            "-m",
            "pip",
            "install",
            "--no-input",
            "--disable-pip-version-check",
            "--no-cache-dir",
            "--no-compile",
            "--no-warn-script-location",
            "--only-binary=:all:",
            "--target",
            str(staging),
            *PINNED_RUNTIME_REQUIREMENTS,
        )
        return InstallPlan(command=command, staging_dir=staging, version=PINNED_RUNTIME_VERSION, timeout=self.install_timeout)

    def _ensure_pip_available(self) -> None:
        try:
            completed = subprocess.run(
                [self.python, "-m", "pip", "--version"],
                capture_output=True,
                text=True,
                timeout=PIP_PROBE_TIMEOUT_SECONDS,
                env=dict(self.environ),
            )
        except (OSError, subprocess.TimeoutExpired) as exc:
            raise LocalTtsRuntimeError(_t("tts.service.local_runtime_pip_missing", detail=str(exc))) from exc
        if completed.returncode != 0:
            raise LocalTtsRuntimeError(
                _t("tts.service.local_runtime_pip_missing", detail=redact_secrets(completed.stderr or ""))
            )

    def _ensure_writable_root(self) -> None:
        try:
            self.root.mkdir(parents=True, exist_ok=True)
            probe = self.root / f".write-{uuid.uuid4().hex[:8]}"
            probe.write_text("ok", encoding="utf-8")
            probe.unlink()
        except OSError as exc:
            raise LocalTtsRuntimeError(
                _t("tts.service.local_runtime_target_readonly", path=str(self.root), detail=str(exc))
            ) from exc
        try:
            free = shutil.disk_usage(self.root).free
        except OSError:
            return
        if free < MIN_FREE_BYTES:
            raise LocalTtsRuntimeError(
                _t("tts.service.local_runtime_disk_low", required_mb=MIN_FREE_BYTES // (1024 * 1024))
            )

    def _cleanup_staging(self) -> None:
        if not self.root.is_dir():
            return
        for entry in self.root.iterdir():
            if entry.is_dir() and entry.name.startswith((STAGING_PREFIX, BACKUP_PREFIX)):
                shutil.rmtree(entry, ignore_errors=True)

    def _verify_pinned_packages(self, staging: Path, version: str) -> None:
        if not (staging / "sherpa_onnx").is_dir():
            raise LocalTtsRuntimeError(_t("tts.service.local_runtime_pin_mismatch", detail="sherpa_onnx missing"))
        for package in PINNED_RUNTIME_PACKAGES:
            found = _dist_info_version(staging, package)
            if found is None:
                raise LocalTtsRuntimeError(
                    _t("tts.service.local_runtime_pin_mismatch", detail=f"{package} metadata missing")
                )
            if found != version:
                raise LocalTtsRuntimeError(
                    _t("tts.service.local_runtime_pin_mismatch", detail=f"{package} {found} != {version}")
                )

    def _publish(self, staging: Path, version: str) -> Path:
        """Atomically make ``staging`` the active runtime; keeps the old on failure."""

        target = self.version_dir(version)
        backup: Path | None = None
        if target.exists():
            backup = self.root / f"{BACKUP_PREFIX}{uuid.uuid4().hex[:8]}"
            os.replace(target, backup)
        try:
            os.replace(staging, target)
        except OSError:
            if backup is not None and backup.exists() and not target.exists():
                os.replace(backup, target)
            raise
        if backup is not None:
            shutil.rmtree(backup, ignore_errors=True)
        self._write_json_atomic(
            self.pointer_path,
            {
                "schema": 1,
                "version": version,
                "path": target.name,
                "installed_at": _utc_now(),
                "packages": {package: version for package in PINNED_RUNTIME_PACKAGES},
            },
        )
        for entry in self.root.iterdir():
            if entry.is_dir() and entry.name.startswith(RUNTIME_DIR_PREFIX) and entry.name != target.name:
                shutil.rmtree(entry, ignore_errors=True)
        return target

    def _install_phase(self) -> str:
        return str(self.read_install_state().get("phase") or "install")

    def _write_install_phase(self, phase: str) -> None:
        state = self.read_install_state() or {}
        state.update({"schema": 1, "status": STATE_INSTALLING, "phase": phase, "version": PINNED_RUNTIME_VERSION})
        self._write_json_atomic(self.state_path, state)

    def _write_failure_state(self, error: str, *, phase: str) -> None:
        payload = dict(self.read_install_state() or {})
        payload.update(
            {
                "schema": 1,
                "status": STATE_FAILED,
                "version": PINNED_RUNTIME_VERSION,
                "phase": phase,
                "finished_at": _utc_now(),
                "error": redact_secrets(error),
                "active_version": self.active_version(),
            }
        )
        try:
            self._write_json_atomic(self.state_path, payload)
        except OSError:
            # A read-only data directory is already reported through the raised
            # error; failing to persist diagnostics must not mask it.
            pass

    # --------------------------------------------------------------- shutdown

    def cancel_install_sync(self) -> None:
        """Stop a running installer without waiting for the event loop.

        Called from the application shutdown path, which may run after the loop
        stopped; the subprocess is killed first so nothing keeps running.
        """

        proc = self._proc
        if proc is not None and proc.returncode is None:
            try:
                proc.kill()
            except (ProcessLookupError, OSError):
                pass
        task = self._task
        loop = self._loop
        if task is None or task.done():
            return
        if loop is not None and not loop.is_closed():
            try:
                loop.call_soon_threadsafe(task.cancel)
            except RuntimeError:
                pass

    async def aclose(self) -> None:
        self.cancel_install_sync()
        task = self._task
        if task is not None and not task.done():
            try:
                await asyncio.wait_for(asyncio.shield(task), timeout=15.0)
            except (asyncio.TimeoutError, asyncio.CancelledError, Exception):  # noqa: BLE001 - shutdown
                pass


def _consume_task_result(task: asyncio.Task[dict[str, Any]]) -> None:
    if task.cancelled():
        return
    try:
        task.exception()
    except (asyncio.CancelledError, Exception):  # noqa: BLE001 - already reported to callers
        pass


async def _read_stream(stream: asyncio.StreamReader | None, sink: list[str]) -> None:
    """Drain one installer stream, keeping only a bounded tail for diagnostics."""

    if stream is None:
        return
    try:
        while True:
            raw = await stream.readline()
            if not raw:
                break
            text = raw.decode("utf-8", errors="replace").rstrip()
            if text:
                sink.append(text)
                if len(sink) > 200:
                    del sink[0]
    except (OSError, ValueError):
        return


def _dist_info_version(staging: Path, package: str) -> str | None:
    normalized = re.sub(r"[-_.]+", "_", package).lower()
    for entry in sorted(staging.glob("*.dist-info")):
        if re.sub(r"[-_.]+", "_", entry.name.split("-", 1)[0]).lower() != normalized:
            continue
        metadata = entry / "METADATA"
        try:
            text = metadata.read_text(encoding="utf-8", errors="replace")
        except OSError:
            continue
        for line in text.splitlines():
            if line.lower().startswith("version:"):
                return line.split(":", 1)[1].strip()
    return None


def _utc_now(timestamp: float | None = None) -> str:
    moment = time.gmtime(timestamp if timestamp is not None else time.time())
    return time.strftime("%Y-%m-%dT%H:%M:%SZ", moment)


__all__ = [
    "DEFAULT_INFERENCE_TIMEOUT_SECONDS",
    "DEFAULT_INSTALL_TIMEOUT_SECONDS",
    "DEFAULT_PROBE_TIMEOUT_SECONDS",
    "InstallPlan",
    "LocalTtsRuntimeError",
    "LocalTtsRuntimeOwner",
    "PINNED_RUNTIME_VERSION",
    "PINNED_RUNTIME_REQUIREMENTS",
    "PlatformSupport",
    "ProbeOutcome",
    "RuntimeStatus",
    "STATE_FAILED",
    "STATE_INSTALLING",
    "STATE_MISSING",
    "STATE_READY",
    "STATE_RESTART_REQUIRED",
    "STATE_UNUSABLE",
    "environment_runtime_present",
    "install_hint",
    "platform_support",
    "redact_secrets",
    "runtime_root",
]